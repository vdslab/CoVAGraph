from datetime import date

from app.services.llm.pricing_check import catalog_name, catalog_rates, compare


def _sku(description: str, usd_per_token: float) -> dict:
    nanos = round(usd_per_token * 1e9)
    return {
        "description": description,
        "pricingInfo": [
            {
                "pricingExpression": {
                    "tieredRates": [{"unitPrice": {"units": "0", "nanos": nanos}}]
                }
            }
        ],
    }


def test_helium_matches_vertex_standard_rates():
    catalog = {"Gemini Helium": {"input": 1.5, "cached_input": 0.075, "output": 7.5}}
    differences = compare(catalog, date(2026, 12, 19))
    assert all(d.model != "gemini-helium" for d in differences)
    assert any(d.model == "gemini-helium" for d in compare({}, date(2026, 12, 19)))


def test_catalog_name_follows_the_billing_catalog():
    assert catalog_name("gemini-4-hydrogen") == "Gemini 4 Hydrogen"
    assert catalog_name("gemini-3.8-flash") == "Gemini 3.8 Flash"
    assert catalog_name("gemini-3.5-flash-lite") == "Gemini 3.5 Flash Lite"
    assert catalog_name("gemini-3.1-pro-preview") == "Gemini 3.1 Pro"


def test_only_standard_global_text_rates_are_read():
    rates = catalog_rates(
        [
            _sku("Gemini 4 Hydrogen Global Text Input - Online Predictions", 1.5e-6),
            _sku("Gemini 4 Hydrogen Global Text Input Caching Online", 7.5e-8),
            _sku("Gemini 4 Hydrogen Global Text Output - Online Predictions", 7.5e-6),
            _sku("Gemini 4 Hydrogen Global Text Input - Offpeak Predictions", 7.5e-7),
            _sku("Gemini 4 Hydrogen Regional Text Input - Online Predictions", 9e-6),
            _sku("Gemini 3.8 Flash Cyber Global Text Output", 1e-6),
            _sku("Gemini 3.8 Flash Global Text Input - Predictions", 1.5e-6),
        ]
    )
    assert rates == {
        "Gemini 4 Hydrogen": {"input": 1.5, "cached_input": 0.075, "output": 7.5},
        "Gemini 3.8 Flash": {"input": 1.5},
    }


def test_compare_reports_a_changed_rate_and_a_missing_model():
    catalog = {
        "Gemini 4 Hydrogen": {"input": 2.0, "cached_input": 0.075, "output": 7.5},
    }
    differences = compare(catalog, date(2026, 12, 11))
    hydrogen = [d for d in differences if d.model == "gemini-4-hydrogen"]
    assert [(d.field, d.table, d.catalog) for d in hydrogen] == [("input", 1.5, 2.0)]
    missing = {d.model for d in differences if d.field == "(not in catalog)"}
    assert "gemini-3.8-flash" in missing
    # Preview models are often unlisted, and retired ones are no longer served.
    assert "gemini-3.1-pro-preview" not in missing
    assert "gemini-2.5-pro" not in missing
