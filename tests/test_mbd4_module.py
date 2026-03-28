import pytest


from api.services.mbd4_module import mbd4_recommendations


def test_mbd4_wt_not_flagged():
    flags, recs, prov = mbd4_recommendations(
        mbd4_status="WT",
        parp1_expression="HIGH",
        rnf144a_expression="LOW",
        prior_gemcitabine_mtd=False,
        prior_cytarabine_mtd=False,
        io_eligible=True,
        tumor_type="UM",
    )
    assert flags == []
    assert recs == []
    assert prov["ruo"] is True


def test_mbd4_lof_axis_a_fires_when_no_prior_gem_cyt():
    flags, recs, prov = mbd4_recommendations(
        mbd4_status="GERMLINE_LOF",
        parp1_expression="NORMAL",
        rnf144a_expression="NORMAL",
        prior_gemcitabine_mtd=False,
        prior_cytarabine_mtd=False,
        io_eligible=False,
        tumor_type="CRC",
    )
    assert "MBD4_DEFICIENT" in flags
    assert "MBD4_CYTIDINE_SL" in flags
    assert prov["axes_fired"]["A"] is True
    assert prov["axes_fired"]["B"] is False
    assert prov["axes_fired"]["C"] is False
    assert any("PMID:36323843" in r for r in recs)


def test_mbd4_lof_axis_b_requires_axis_a_and_io_eligible():
    flags, recs, prov = mbd4_recommendations(
        mbd4_status="SOMATIC_BIALLELIC_LOF",
        parp1_expression="NORMAL",
        rnf144a_expression="NORMAL",
        prior_gemcitabine_mtd=False,
        prior_cytarabine_mtd=False,
        io_eligible=True,
        tumor_type="UM",
    )
    assert prov["axes_fired"]["A"] is True
    assert prov["axes_fired"]["B"] is True
    assert "MBD4_HYPERMUTATOR_IO" in flags
    assert any("PMID:35863105" in r for r in recs)


def test_mbd4_lof_axis_c_parp_experimental_only_for_parp1_high_rnf144a_low():
    flags, recs, prov = mbd4_recommendations(
        mbd4_status="GERMLINE_LOF",
        parp1_expression="HIGH",
        rnf144a_expression="LOW",
        prior_gemcitabine_mtd=False,
        prior_cytarabine_mtd=False,
        io_eligible=False,
        tumor_type="OTHER",
    )
    assert prov["axes_fired"]["A"] is True
    assert prov["axes_fired"]["C"] is True
    assert "MBD4_PARP_EXPERIMENTAL" in flags
    assert any("PMID:29212245" in r for r in recs)


def test_mbd4_lof_axis_a_blocked_by_prior_cytidine_analog_exposure():
    flags, recs, prov = mbd4_recommendations(
        mbd4_status="GERMLINE_LOF",
        parp1_expression="HIGH",
        rnf144a_expression="LOW",
        prior_gemcitabine_mtd=True,
        prior_cytarabine_mtd=False,
        io_eligible=True,
        tumor_type="UM",
    )
    assert "MBD4_DEFICIENT" in flags
    assert "MBD4_CYTIDINE_SL" not in flags
    assert "MBD4_HYPERMUTATOR_IO" not in flags
    assert "MBD4_PARP_EXPERIMENTAL" not in flags
    assert prov["axes_fired"]["A"] is False


def test_mbd4_invalid_expression_raises():
    with pytest.raises(ValueError):
        mbd4_recommendations(
            mbd4_status="GERMLINE_LOF",
            parp1_expression="VERY_HIGH",
            rnf144a_expression="LOW",
            prior_gemcitabine_mtd=False,
            prior_cytarabine_mtd=False,
            io_eligible=True,
        )

