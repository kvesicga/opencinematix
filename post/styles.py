import base64
import sqlite3
import xml.etree.ElementTree as ET
import zlib
from collections import namedtuple

Style = namedtuple("Style", ["name", "description", "items"])

INT_FIELDS = ("num", "module", "enabled", "blendop_version", "multi_priority")


def decode(text):
    if text.startswith("gz"):
        return zlib.decompress(base64.b64decode(text[4:]))
    return bytes.fromhex(text)


def read_style(path):
    root = ET.parse(path).getroot()
    info = root.find("info")
    items = []
    for plugin in root.find("style").findall("plugin"):
        item = {field: int(plugin.findtext(field)) for field in INT_FIELDS}
        item["operation"] = plugin.findtext("operation")
        item["op_params"] = decode(plugin.findtext("op_params", ""))
        item["blendop_params"] = decode(plugin.findtext("blendop_params", ""))
        item["multi_name"] = plugin.findtext("multi_name", "")
        items.append(item)
    return Style(info.findtext("name"), info.findtext("description", ""), items)


NR_PRESET = "wavelets: chroma only"
NR_BASE = "opencinematix"
NR_SUFFIX = " | NR"
ITEM_COLUMNS = (
    "num", "module", "operation", "op_params", "enabled",
    "blendop_params", "blendop_version", "multi_priority", "multi_name",
)


def replace_style(con, name, description, items):
    con.execute(
        "DELETE FROM style_items WHERE styleid IN (SELECT id FROM styles WHERE name = ?)",
        (name,),
    )
    con.execute("DELETE FROM styles WHERE name = ?", (name,))
    cursor = con.execute(
        "INSERT INTO styles (name, description, iop_list) VALUES (?, ?, NULL)",
        (name, description),
    )
    for item in items:
        con.execute(
            "INSERT INTO style_items (styleid, num, module, operation, op_params, "
            "enabled, blendop_params, blendop_version, multi_priority, multi_name) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (cursor.lastrowid, *(item[column] for column in ITEM_COLUMNS)),
        )


def import_styles(db_path, paths):
    names = []
    con = sqlite3.connect(db_path)
    try:
        with con:
            for path in paths:
                style = read_style(path)
                replace_style(con, style.name, style.description, style.items)
                names.append(style.name)
    finally:
        con.close()
    return names


def read_items(con, name):
    rows = con.execute(
        "SELECT " + ", ".join(ITEM_COLUMNS) + " FROM style_items "
        "WHERE styleid = (SELECT id FROM styles WHERE name = ?) ORDER BY num",
        (name,),
    ).fetchall()
    return [dict(zip(ITEM_COLUMNS, row)) for row in rows]


def add_nr_styles(db_path, names):
    con = sqlite3.connect(db_path)
    try:
        try:
            preset = con.execute(
                "SELECT op_version, op_params, enabled, blendop_params, blendop_version, "
                "multi_priority FROM presets WHERE name = ? AND operation = 'denoiseprofile'",
                (NR_PRESET,),
            ).fetchone()
        except sqlite3.OperationalError:
            return False
        if preset is None:
            return False
        version, op_params, enabled, blendop_params, blendop_version, priority = preset

        def nr_item(num):
            return {
                "num": num,
                "module": version,
                "operation": "denoiseprofile",
                "op_params": op_params,
                "enabled": enabled,
                "blendop_params": blendop_params,
                "blendop_version": blendop_version,
                "multi_priority": priority,
                "multi_name": "",
            }

        with con:
            for name in names:
                items = read_items(con, name)
                row = con.execute("SELECT description FROM styles WHERE name = ?", (name,)).fetchone()
                num = max((item["num"] for item in items), default=-1) + 1
                replace_style(con, name + NR_SUFFIX, row[0] if row else "", items + [nr_item(num)])
            replace_style(con, NR_BASE + NR_SUFFIX, "", [nr_item(0)])
    finally:
        con.close()
    return True
