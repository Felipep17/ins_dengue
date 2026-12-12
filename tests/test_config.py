import copy

import pytest
import yaml

from ins_dengue.config import DEFAULT_CONFIG, ConfigError, load_settings, validate_config


def test_default_config_is_valid():
    s = load_settings()
    assert {"imerg", "agera5"} == set(s.climate_sources)
    assert s.climate_sources["imerg"]["variables"]["precipitation"]["agg"] == "sum"  # la lluvia se acumula


def test_rejects_bad_agg():
    cfg = yaml.safe_load(DEFAULT_CONFIG.read_text("utf-8"))
    bad = copy.deepcopy(cfg)
    bad["climate"]["sources"]["imerg"]["variables"]["precipitation"]["agg"] = "median"
    with pytest.raises(ConfigError):
        validate_config(bad)
    bad = copy.deepcopy(cfg)
    bad["sivigila"]["years"] = [2000, 2025]
    with pytest.raises(ConfigError):
        validate_config(bad)


def test_dotenv_vacio_no_tapa(tmp_path, monkeypatch):
    from ins_dengue.config import _load_dotenv

    monkeypatch.delenv("CDSAPI_KEY", raising=False)
    monkeypatch.delenv("X_LLENA", raising=False)
    f = tmp_path / ".env"
    f.write_text("CDSAPI_KEY=\nX_LLENA=1\n", encoding="utf-8")
    _load_dotenv(f)
    import os

    assert "CDSAPI_KEY" not in os.environ and os.environ["X_LLENA"] == "1"
