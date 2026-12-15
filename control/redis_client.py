import json
import logging
import redis
import threading

CHANNEL_CONTROLS = "cp_controls"
CHANNEL_STATS = "cp_stats"

LISTEN_TIMEOUT = 0.1
JOIN_TIMEOUT = 2.0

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

        self._stop = threading.Event()
        self._close_lock = threading.Lock()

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

    def close(self):
        with self._close_lock:
            if self._stop.is_set():
                return
            self._stop.set()

        if threading.current_thread() is not self.listener:
            self.listener.join(timeout = JOIN_TIMEOUT)
            if self.listener.is_alive():
                logger.warning("redis listener still running after close")

    def _listen(self):
        try:
            while not self._stop.is_set():
                message = self.pubsub.get_message(timeout = LISTEN_TIMEOUT)
                if message is None or message["type"] != "message":
                    continue
                if self._stop.is_set():
                    break
                try:
                    if message["channel"] == self.stats_channel:
                        self._handle_stats(message["data"])
                    else:
                        self._handle_change(message["data"])
                except Exception:
                    logger.exception("redis listener callback failed")
        finally:
            self._release()

    def _release(self):
        try:
            self.pubsub.unsubscribe()
            self.pubsub.close()
            self.r.close()
            self.r.connection_pool.disconnect()
        except Exception:
            logger.exception("redis client cleanup failed")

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
