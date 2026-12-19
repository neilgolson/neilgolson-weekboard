from app.status import derived_status, display


def test_derived_from_observed_when_no_confirmed_status():
    assert derived_status("hoa", 7, True) == "for_rent"
    assert derived_status("hoa_ar", 3, True) == "partly_rented"
    assert derived_status("hoa", 0, False) == "hold_unconfirmed"
    assert derived_status("owner", 7, True) == "owner_rental"
    assert derived_status("owner", 0, False) == "owner_use"


def test_confirmed_layer_wins_over_observed():
    d = display("hoa", "rented", 0, False)
    assert d.status == "rented" and d.confirmed and d.css == "rented"


def test_confirmed_classes_match_artifact():
    assert display("hoa", "exchange", 0, False).css == "exch"
    assert display("hoa", "maintenance", 0, False).css == "maint"
    assert display("hoa", "owner_use", 0, False).css == "owner"
    assert display("hoa", "for_sale", 0, False).css == "sale"
    assert display("hoa", "back_up_for_rent", 0, False).css == "up"
    assert display("hoa", "not_answered", 0, False).css == "nab"


def test_ar_dot_only_without_confirmed_status():
    assert display("hoa_ar", None, 7, True).ar_dot
    assert not display("hoa_ar", "rented", 0, False).ar_dot


def test_disagreement_marker():
    # CGL says for rent, the site doesn't list it: a question for the next CGL email.
    assert display("hoa", "for_rent", 0, False).disagree
    assert not display("hoa", "for_rent", 7, True).disagree
    # CGL says rented but the site still shows it open.
    assert display("hoa", "rented", 7, True).disagree
