from ins_dengue.domain.divipola import is_valid, normalize_cod_mpio, normalize_mpio


def test_normalize_mpio_variants():
    assert normalize_mpio("5", "1") == "05001"
    assert normalize_mpio("05", "05001") == "05001"
    assert normalize_mpio(76.0, "1.0") == "76001"
    assert normalize_mpio("11", "001") == "11001"


def test_foreign_residence_is_null():
    assert normalize_mpio("01", "862") is None  # exterior: 01 + código de país
    assert normalize_mpio("05", "000") is None
    assert normalize_mpio(None, "001") is None


def test_cod_mpio():
    assert normalize_cod_mpio("5001") == "05001"
    assert normalize_cod_mpio("99000") is None
    assert is_valid("88001") and not is_valid("01001")
