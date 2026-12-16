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


def import_styles(db_path, paths):
    names = []
    con = sqlite3.connect(db_path)
    try:
        with con:
            for path in paths:
                style = read_style(path)
                con.execute(
                    "DELETE FROM style_items WHERE styleid IN (SELECT id FROM styles WHERE name = ?)",
                    (style.name,),
                )
                con.execute("DELETE FROM styles WHERE name = ?", (style.name,))
                cursor = con.execute(
                    "INSERT INTO styles (name, description, iop_list) VALUES (?, ?, NULL)",
                    (style.name, style.description),
                )
                for item in style.items:
                    con.execute(
                        "INSERT INTO style_items (styleid, num, module, operation, op_params, "
                        "enabled, blendop_params, blendop_version, multi_priority, multi_name) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (
                            cursor.lastrowid,
                            item["num"],
                            item["module"],
                            item["operation"],
                            item["op_params"],
                            item["enabled"],
                            item["blendop_params"],
                            item["blendop_version"],
                            item["multi_priority"],
                            item["multi_name"],
                        ),
                    )
                names.append(style.name)
    finally:
        con.close()
    return names
