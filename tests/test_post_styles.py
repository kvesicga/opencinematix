import base64
import sqlite3
import zlib
from pathlib import Path

import pytest

from post import styles as styles_module
from post.styles import decode, import_styles, read_style

STYLES_DIR = Path(__file__).resolve().parent.parent / "post" / "styles" / "t3mujinpack"
HP5 = STYLES_DIR / "t3mujinpack - Black and White_Ilford HP5 Plus 400.dtstyle"
HP5_NAME = "t3mujinpack - Black and White|Ilford HP5 Plus 400"
ITEM_KEYS = {
    "num",
    "module",
    "operation",
    "op_params",
    "enabled",
    "blendop_params",
    "blendop_version",
    "multi_priority",
    "multi_name",
}


def all_files():
    return sorted(STYLES_DIR.glob("*.dtstyle"))


@pytest.fixture
def db_path(tmp_path):
    path = tmp_path / "data.db"
    con = sqlite3.connect(path)
    con.execute(
        "CREATE TABLE styles (id INTEGER PRIMARY KEY, name VARCHAR, "
        "description VARCHAR, iop_list VARCHAR)"
    )
    con.execute(
        "CREATE TABLE style_items (styleid INTEGER, num INTEGER, module INTEGER, "
        "operation VARCHAR(256), op_params BLOB, enabled INTEGER, "
        "blendop_params BLOB, blendop_version INTEGER, multi_priority INTEGER, "
        "multi_name VARCHAR(256))"
    )
    con.commit()
    con.close()

    return path


def query(path, sql, args=()):
    con = sqlite3.connect(path)
    try:
        return con.execute(sql, args).fetchall()
    finally:
        con.close()


def test_decode_gz():
    raw = bytes(range(200)) * 3
    text = "gz12" + base64.b64encode(zlib.compress(raw)).decode()

    assert decode(text) == raw


def test_decode_gz_ignores_digits_of_prefix():
    raw = b"hello darktable"
    text = "gz99" + base64.b64encode(zlib.compress(raw)).decode()

    assert decode(text) == raw


def test_decode_hex():
    assert decode("00ff10abCD") == bytes([0x00, 0xFF, 0x10, 0xAB, 0xCD])


def test_decode_empty_hex():
    assert decode("") == b""


def test_read_style_hp5_info():
    style = read_style(HP5)

    assert style.name == HP5_NAME
    assert "Ilford HP5 Plus 400" in style.description
    assert "B&W" in style.description


def test_read_style_accepts_str_path():
    assert read_style(str(HP5)).name == HP5_NAME


def test_read_style_hp5_items():
    items = read_style(HP5).items

    assert [i["operation"] for i in items] == ["tonecurve", "channelmixerrgb"]
    assert [i["num"] for i in items] == [2, 3]
    assert [i["module"] for i in items] == [5, 3]
    assert [i["enabled"] for i in items] == [1, 1]
    assert [i["blendop_version"] for i in items] == [9, 13]
    assert [i["multi_priority"] for i in items] == [0, 0]
    assert items[0]["multi_name"] == ""
    assert items[1]["multi_name"] == "t3mujinpack channel mixer"


def test_read_style_hp5_item_types():
    for item in read_style(HP5).items:
        assert set(item) == ITEM_KEYS
        assert isinstance(item["num"], int)
        assert isinstance(item["module"], int)
        assert isinstance(item["enabled"], int)
        assert isinstance(item["blendop_version"], int)
        assert isinstance(item["multi_priority"], int)
        assert isinstance(item["op_params"], bytes)
        assert isinstance(item["blendop_params"], bytes)
        assert len(item["op_params"]) > 0
        assert len(item["blendop_params"]) > 0


def test_read_style_params_are_decoded():
    item = read_style(HP5).items[0]

    assert not item["op_params"].startswith(b"gz")
    assert len(item["op_params"]) > 100


def test_read_style_empty_description(tmp_path):
    path = tmp_path / "x.dtstyle"
    path.write_text(
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<darktable_style version="1.0"><info><name>n</name>'
        "<description></description></info><style></style></darktable_style>"
    )

    style = read_style(path)

    assert style.name == "n"
    assert style.description == ""
    assert style.items == []


def test_read_style_hex_params(tmp_path):
    path = tmp_path / "x.dtstyle"
    path.write_text(
        '<darktable_style version="1.0"><info><name>n</name>'
        "<description>d</description></info><style><plugin><num>1</num>"
        "<module>2</module><operation>exposure</operation>"
        "<op_params>0a0b</op_params><enabled>0</enabled>"
        "<blendop_params>ff</blendop_params><blendop_version>7</blendop_version>"
        "<multi_priority>1</multi_priority><multi_name></multi_name>"
        "</plugin></style></darktable_style>"
    )

    item = read_style(path).items[0]

    assert item["op_params"] == b"\x0a\x0b"
    assert item["blendop_params"] == b"\xff"
    assert item["enabled"] == 0
    assert item["multi_priority"] == 1


def test_all_vendored_files_read():
    files = all_files()

    assert len(files) == 53
    for path in files:
        style = read_style(path)
        assert style.name
        assert len(style.items) >= 1


def test_all_vendored_names_unique():
    names = [read_style(p).name for p in all_files()]

    assert len(set(names)) == len(names)


def test_import_single_style(db_path):
    names = import_styles(db_path, [HP5])

    assert names == [HP5_NAME]
    rows = query(db_path, "SELECT id, name, description, iop_list FROM styles")
    assert len(rows) == 1
    assert rows[0][1] == HP5_NAME
    assert rows[0][2] == read_style(HP5).description
    assert rows[0][3] is None


def test_import_items_content(db_path):
    import_styles(db_path, [HP5])
    style = read_style(HP5)

    rows = query(
        db_path,
        "SELECT num, module, operation, op_params, enabled, blendop_params, "
        "blendop_version, multi_priority, multi_name FROM style_items ORDER BY num",
    )

    assert len(rows) == 2
    for row, item in zip(rows, style.items):
        assert row == (
            item["num"],
            item["module"],
            item["operation"],
            item["op_params"],
            item["enabled"],
            item["blendop_params"],
            item["blendop_version"],
            item["multi_priority"],
            item["multi_name"],
        )


def test_import_several_files(db_path):
    files = all_files()[:5]

    names = import_styles(db_path, files)

    assert names == [read_style(p).name for p in files]
    assert query(db_path, "SELECT COUNT(*) FROM styles")[0][0] == 5
    expected_items = sum(len(read_style(p).items) for p in files)
    assert query(db_path, "SELECT COUNT(*) FROM style_items")[0][0] == expected_items


def test_import_links_items_to_right_style(db_path):
    files = all_files()[:4]
    import_styles(db_path, files)

    for path in files:
        style = read_style(path)
        rows = query(
            db_path,
            "SELECT i.operation FROM style_items i JOIN styles s "
            "ON s.id = i.styleid WHERE s.name = ? ORDER BY i.num",
            (style.name,),
        )
        assert [r[0] for r in rows] == [i["operation"] for i in style.items]


def test_import_no_orphan_items(db_path):
    import_styles(db_path, all_files()[:4])

    orphans = query(
        db_path,
        "SELECT COUNT(*) FROM style_items WHERE styleid NOT IN "
        "(SELECT id FROM styles)",
    )

    assert orphans[0][0] == 0


def test_import_twice_is_idempotent(db_path):
    files = all_files()[:6]
    import_styles(db_path, files)
    import_styles(db_path, files)

    assert query(db_path, "SELECT COUNT(*) FROM styles")[0][0] == 6
    expected_items = sum(len(read_style(p).items) for p in files)
    assert query(db_path, "SELECT COUNT(*) FROM style_items")[0][0] == expected_items
    names = [r[0] for r in query(db_path, "SELECT name FROM styles")]
    assert len(set(names)) == 6
    orphans = query(
        db_path,
        "SELECT COUNT(*) FROM style_items WHERE styleid NOT IN "
        "(SELECT id FROM styles)",
    )
    assert orphans[0][0] == 0


def test_reimport_replaces_changed_style(db_path):
    con = sqlite3.connect(db_path)
    con.execute("INSERT INTO styles (id, name, description) VALUES (7, ?, 'old')", (HP5_NAME,))
    con.execute(
        "INSERT INTO style_items (styleid, num, operation) VALUES (7, 1, 'stale')"
    )
    con.commit()
    con.close()

    import_styles(db_path, [HP5])

    rows = query(db_path, "SELECT id, description FROM styles WHERE name = ?", (HP5_NAME,))
    assert len(rows) == 1
    assert rows[0][1] == read_style(HP5).description
    ops = [r[0] for r in query(db_path, "SELECT operation FROM style_items ORDER BY num")]
    assert ops == ["tonecurve", "channelmixerrgb"]


def test_unrelated_style_untouched(db_path):
    con = sqlite3.connect(db_path)
    con.execute(
        "INSERT INTO styles (id, name, description, iop_list) "
        "VALUES (1, 'mine', 'my style', 'x')"
    )
    con.execute(
        "INSERT INTO style_items (styleid, num, module, operation, op_params, "
        "enabled, blendop_params, blendop_version, multi_priority, multi_name) "
        "VALUES (1, 0, 1, 'exposure', X'0102', 1, X'03', 5, 0, 'm')"
    )
    con.commit()
    con.close()

    import_styles(db_path, all_files()[:3])
    import_styles(db_path, all_files()[:3])

    assert query(db_path, "SELECT * FROM styles WHERE id = 1") == [
        (1, "mine", "my style", "x")
    ]
    assert query(db_path, "SELECT * FROM style_items WHERE styleid = 1") == [
        (1, 0, 1, "exposure", b"\x01\x02", 1, b"\x03", 5, 0, "m")
    ]
    assert query(db_path, "SELECT COUNT(*) FROM styles")[0][0] == 4


def test_import_all_vendored_files(db_path):
    files = all_files()

    names = import_styles(db_path, files)

    assert len(names) == 53
    assert query(db_path, "SELECT COUNT(*) FROM styles")[0][0] == 53


def test_import_empty_list(db_path):
    assert import_styles(db_path, []) == []
    assert query(db_path, "SELECT COUNT(*) FROM styles")[0][0] == 0


def test_import_is_committed(db_path):
    import_styles(db_path, [HP5])

    con = sqlite3.connect(db_path)
    try:
        assert con.execute("SELECT COUNT(*) FROM styles").fetchone()[0] == 1
    finally:
        con.close()


def test_module_has_no_nr_styles():
    assert not hasattr(styles_module, "add_nr_styles")
    assert not hasattr(styles_module, "NR_SUFFIX")


def test_import_creates_no_nr_styles(db_path):
    import_styles(db_path, [HP5])

    names = [row[0] for row in query(db_path, "SELECT name FROM styles")]
    assert not any(name.endswith("| NR") for name in names)
