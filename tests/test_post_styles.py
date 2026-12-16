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


def add_nr_styles(*args):
    return styles_module.add_nr_styles(*args)


NR_NAME = "wavelets: chroma only"
PRESET = dict(
    op_version=11,
    op_params=b"\x01\x02\x03\x04",
    enabled=1,
    blendop_params=b"\x0a\x0b",
    blendop_version=13,
    multi_priority=0,
)
ITEM_SQL = (
    "SELECT num, module, operation, op_params, enabled, blendop_params, "
    "blendop_version, multi_priority, multi_name FROM style_items "
    "WHERE styleid = (SELECT id FROM styles WHERE name = ?) ORDER BY num"
)


def add_preset(path, name=NR_NAME, operation="denoiseprofile", **changes):
    values = {**PRESET, **changes}
    con = sqlite3.connect(path)
    con.execute(
        "CREATE TABLE IF NOT EXISTS presets (name VARCHAR, description VARCHAR, "
        "operation VARCHAR, op_version INTEGER, op_params BLOB, enabled INTEGER, "
        "blendop_params BLOB, blendop_version INTEGER, multi_priority INTEGER, "
        "multi_name VARCHAR(256), model, maker, lens, iso_min, writeprotect, "
        "autoapply, filter, def, format)"
    )
    con.execute(
        "INSERT INTO presets (name, description, operation, op_version, op_params, "
        "enabled, blendop_params, blendop_version, multi_priority, multi_name, "
        "writeprotect, autoapply) VALUES (?, 'd', ?, ?, ?, ?, ?, ?, ?, NULL, 1, 0)",
        (
            name,
            operation,
            values["op_version"],
            values["op_params"],
            values["enabled"],
            values["blendop_params"],
            values["blendop_version"],
            values["multi_priority"],
        ),
    )
    con.commit()
    con.close()


def add_style(path, name, nums):
    con = sqlite3.connect(path)
    cursor = con.execute(
        "INSERT INTO styles (name, description, iop_list) VALUES (?, 'desc', NULL)",
        (name,),
    )
    for num in nums:
        con.execute(
            "INSERT INTO style_items (styleid, num, module, operation, op_params, "
            "enabled, blendop_params, blendop_version, multi_priority, multi_name) "
            "VALUES (?, ?, ?, ?, ?, 1, ?, 9, 2, ?)",
            (cursor.lastrowid, num, num + 20, f"op{num}", bytes([num, 7]), bytes([num]), f"m{num}"),
        )
    con.commit()
    con.close()


@pytest.fixture
def nr_db(db_path):
    add_preset(db_path)
    return db_path


def test_nr_returns_true(nr_db):
    add_style(nr_db, "a", [1])

    assert add_nr_styles(nr_db, ["a"]) is True


def test_nr_adds_item_with_preset_values(nr_db):
    add_style(nr_db, "a", [1, 4])

    add_nr_styles(nr_db, ["a"])

    rows = query(nr_db, ITEM_SQL, ("a | NR",))
    assert len(rows) == 3
    assert rows[-1] == (
        5,
        11,
        "denoiseprofile",
        PRESET["op_params"],
        1,
        PRESET["blendop_params"],
        13,
        0,
        "",
    )


def test_nr_multi_name_is_empty_string_not_null(nr_db):
    add_style(nr_db, "a", [1])

    add_nr_styles(nr_db, ["a"])

    assert query(nr_db, ITEM_SQL, ("a | NR",))[-1][8] == ""
    assert query(nr_db, ITEM_SQL, ("opencinematix | NR",))[-1][8] == ""


def test_nr_copies_source_items_unchanged(nr_db):
    add_style(nr_db, "a", [1, 4])

    add_nr_styles(nr_db, ["a"])

    assert query(nr_db, ITEM_SQL, ("a | NR",))[:2] == query(nr_db, ITEM_SQL, ("a",))


def test_nr_num_uses_max_not_count(nr_db):
    add_style(nr_db, "a", [2, 9, 3])

    add_nr_styles(nr_db, ["a"])

    assert query(nr_db, ITEM_SQL, ("a | NR",))[-1][0] == 10


def test_nr_style_without_items_gets_num_zero(nr_db):
    add_style(nr_db, "a", [])

    add_nr_styles(nr_db, ["a"])

    rows = query(nr_db, ITEM_SQL, ("a | NR",))
    assert [r[0] for r in rows] == [0]


def test_nr_copies_description(nr_db):
    add_style(nr_db, "a", [1])

    add_nr_styles(nr_db, ["a"])

    assert query(nr_db, "SELECT description FROM styles WHERE name = 'a | NR'") == [("desc",)]


def test_nr_base_style_has_only_the_item(nr_db):
    add_style(nr_db, "a", [1])

    add_nr_styles(nr_db, ["a"])

    rows = query(nr_db, ITEM_SQL, ("opencinematix | NR",))
    assert len(rows) == 1
    assert rows[0][:3] == (0, 11, "denoiseprofile")
    assert rows[0][3] == PRESET["op_params"]


def test_nr_base_style_written_without_names(nr_db):
    assert add_nr_styles(nr_db, []) is True

    assert len(query(nr_db, ITEM_SQL, ("opencinematix | NR",))) == 1
    assert query(nr_db, "SELECT COUNT(*) FROM styles")[0][0] == 1


def test_nr_several_names(nr_db):
    add_style(nr_db, "a", [1])
    add_style(nr_db, "b", [1, 2, 3])

    add_nr_styles(nr_db, ["a", "b"])

    assert len(query(nr_db, ITEM_SQL, ("a | NR",))) == 2
    assert len(query(nr_db, ITEM_SQL, ("b | NR",))) == 4
    assert query(nr_db, "SELECT COUNT(*) FROM styles")[0][0] == 5


def test_nr_twice_has_no_duplicates(nr_db):
    add_style(nr_db, "a", [1, 2])
    add_nr_styles(nr_db, ["a"])
    first = query(nr_db, "SELECT COUNT(*) FROM style_items")[0][0]

    add_nr_styles(nr_db, ["a"])

    assert query(nr_db, "SELECT COUNT(*) FROM styles")[0][0] == 3
    assert query(nr_db, "SELECT COUNT(*) FROM style_items")[0][0] == first
    assert len(query(nr_db, ITEM_SQL, ("a | NR",))) == 3
    assert len(query(nr_db, ITEM_SQL, ("opencinematix | NR",))) == 1
    orphans = query(
        nr_db,
        "SELECT COUNT(*) FROM style_items WHERE styleid NOT IN (SELECT id FROM styles)",
    )
    assert orphans[0][0] == 0


def test_nr_replaces_stale_nr_style(nr_db):
    add_style(nr_db, "a", [1])
    add_style(nr_db, "a | NR", [5, 6, 7])

    add_nr_styles(nr_db, ["a"])

    rows = query(nr_db, ITEM_SQL, ("a | NR",))
    assert [r[2] for r in rows] == ["op1", "denoiseprofile"]
    assert query(nr_db, "SELECT COUNT(*) FROM styles WHERE name = 'a | NR'")[0][0] == 1


def test_nr_leaves_source_styles_untouched(nr_db):
    add_style(nr_db, "a", [1, 2])
    before_styles = query(nr_db, "SELECT * FROM styles WHERE name = 'a'")
    before_items = query(nr_db, "SELECT * FROM style_items WHERE styleid = ?", (before_styles[0][0],))

    add_nr_styles(nr_db, ["a"])
    add_nr_styles(nr_db, ["a"])

    assert query(nr_db, "SELECT * FROM styles WHERE name = 'a'") == before_styles
    assert (
        query(nr_db, "SELECT * FROM style_items WHERE styleid = ?", (before_styles[0][0],))
        == before_items
    )


def test_nr_missing_preset_returns_false_and_writes_nothing(db_path):
    add_preset(db_path, name="other")
    add_style(db_path, "a", [1])

    assert add_nr_styles(db_path, ["a"]) is False

    assert query(db_path, "SELECT name FROM styles") == [("a",)]
    assert query(db_path, "SELECT COUNT(*) FROM style_items")[0][0] == 1


def test_nr_preset_of_other_operation_is_ignored(db_path):
    add_preset(db_path, operation="exposure")
    add_style(db_path, "a", [1])

    assert add_nr_styles(db_path, ["a"]) is False

    assert query(db_path, "SELECT COUNT(*) FROM styles")[0][0] == 1


def test_nr_empty_presets_table_returns_false(db_path):
    add_preset(db_path)
    con = sqlite3.connect(db_path)
    con.execute("DELETE FROM presets")
    con.commit()
    con.close()

    assert add_nr_styles(db_path, []) is False
    assert query(db_path, "SELECT COUNT(*) FROM styles")[0][0] == 0


def test_nr_picks_right_preset_among_others(db_path):
    add_preset(db_path, name="wavelets: coarse", op_version=3, op_params=b"x")
    add_preset(db_path)
    add_preset(db_path, name=NR_NAME, operation="other", op_version=4, op_params=b"y")
    add_style(db_path, "a", [1])

    add_nr_styles(db_path, ["a"])

    row = query(db_path, ITEM_SQL, ("a | NR",))[-1]
    assert row[1] == 11
    assert row[3] == PRESET["op_params"]


def test_nr_is_committed(nr_db):
    add_style(nr_db, "a", [1])

    add_nr_styles(nr_db, ["a"])

    con = sqlite3.connect(nr_db)
    try:
        assert con.execute("SELECT COUNT(*) FROM styles").fetchone()[0] == 3
    finally:
        con.close()
