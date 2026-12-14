import json
import logging
import redis
import threading

CHANNEL_CONTROLS = "cp_controls"
CHANNEL_STATS = "cp_stats"

logger = logging.getLogger(__name__)


class RedisClient:
    def __init__(self,
                 host = "127.0.0.1",
                 port = 6379,
                 db = 0,
                 channel = CHANNEL_CONTROLS,
                 on_change = None,
                 stats_channel = CHANNEL_STATS,
                 on_stats = None):

        self.r = redis.Redis(host = host,
                             port = port,
                             db = db,
                             decode_responses = True)

        self.channel = channel
        self.stats_channel = stats_channel

        self.local_updates = set()
        self.lock = threading.Lock()

        self.on_change = on_change
        self.on_stats = on_stats

        self.pubsub = self.r.pubsub()
        self.pubsub.subscribe(self.channel, self.stats_channel)
        self.listener = threading.Thread(target = self._listen,
                                         daemon = True)
        self.listener.start()

    def get(self, key):
        return self.r.get(key)

    def set(self, key, value):
        with self.lock:
            self.local_updates.add(key)
        self.r.set(key, value)
        self.r.publish(self.channel, key)

    def _listen(self):
        for message in self.pubsub.listen():
            if message["type"] != "message":
                continue
            try:
                if message["channel"] == self.stats_channel:
                    self._handle_stats(message["data"])
                else:
                    self._handle_change(message["data"])
            except Exception:
                logger.exception("redis listener callback failed")

    def _handle_stats(self, data):
        try:
            stats = json.loads(data)
        except ValueError:
            logger.warning("dropping invalid stats message: %r", data)
            return
        if not isinstance(stats, dict):
            logger.warning("dropping non-object stats message: %r", data)
            return
        if self.on_stats:
            self.on_stats(stats)

    def _handle_change(self, key):
        with self.lock:
            if key in self.local_updates:
                self.local_updates.discard(key)
                return

        if self.on_change:
            self.on_change(key, self.get(key))
