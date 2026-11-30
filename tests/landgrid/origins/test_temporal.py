import json
import zipfile
from io import BytesIO

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq
import pytest


def test_projects_census_growth_over_a_shorter_interval() -> None:
    from landgrid.origins.temporal import projected_growth_factor

    factor = projected_growth_factor(
        90, 120, observed_years=6, projected_years=2
    )
    assert factor == pytest.approx((4 / 3) ** (1 / 3))


@pytest.mark.parametrize(
    ("start", "end"),
    [(0, 10), (-1, 10), (10, -1), (float("nan"), 10)],
)
def test_rejects_invalid_growth_inputs(start: float, end: float) -> None:
    from landgrid.origins.temporal import projected_growth_factor

    with pytest.raises(ValueError, match="growth"):
        projected_growth_factor(start, end, observed_years=6, projected_years=2)


def test_rescales_age_margins_to_grown_individual_total() -> None:
    from landgrid.origins.temporal import rescale_age_margins

    adjusted, adjustment = rescale_age_margins(
        {"child": 20.0, "adult": 30.0}, individual_total=60.0
    )
    assert adjusted == {"child": 24.0, "adult": 36.0}
    assert adjustment == pytest.approx(1.2)


def test_summarizes_natural_cell_age_adjustment_deciles_and_outliers() -> None:
    from landgrid.origins.temporal import _natural_age_adjustment_distribution

    with duckdb.connect() as connection:
        connection.execute(
            """
            CREATE TEMP TABLE _temporal_natural_adjustment(adjustment DOUBLE)
            """
        )
        connection.execute(
            "INSERT INTO _temporal_natural_adjustment VALUES "
            "(0.4), (0.5), (1.0), (2.0), (2.1)"
        )
        distribution = _natural_age_adjustment_distribution(connection)

    assert distribution["median"] == pytest.approx(1.0)
    assert distribution["deciles"]["p10"] == pytest.approx(0.44)
    assert distribution["deciles"]["p90"] == pytest.approx(2.06)
    assert distribution["below_0_5"] == 1
    assert distribution["above_2"] == 1


def test_rejects_positive_individuals_without_age_support() -> None:
    from landgrid.origins.temporal import rescale_age_margins

    with pytest.raises(ValueError, match="age margin"):
        rescale_age_margins({"child": 0.0, "adult": 0.0}, individual_total=1.0)


def test_allocates_grown_commune_totals_and_reconciles_age_margins() -> None:
    from landgrid.origins.temporal import allocate_commune_controls

    base = pa.Table.from_pylist([
        {
            "commune_code": "a", "ind": 10.0, "age_child": 3.0,
            "age_adult": 3.0, "men": 5.0,
        },
        {
            "commune_code": "b", "ind": 20.0, "age_child": 10.0,
            "age_adult": 10.0, "men": 12.0,
        },
    ])
    growth = pa.Table.from_pylist([
        {
            "commune_code": "a", "ind": 2.0, "age_child": 1.0,
            "age_adult": 3.0, "men": 1.2,
        },
        {
            "commune_code": "b", "ind": 1.0, "age_child": 1.0,
            "age_adult": 1.0, "men": 1.0,
        },
    ])
    weights = pa.Table.from_pylist([
        {
            "cell_id": 1, "commune_code": "a", "ind": 1.0,
            "age_child": 1.0, "age_adult": 1.0, "men": 1.0,
        },
        {
            "cell_id": 2, "commune_code": "a", "ind": 3.0,
            "age_child": 3.0, "age_adult": 1.0, "men": 3.0,
        },
        {
            "cell_id": 2, "commune_code": "b", "ind": 1.0,
            "age_child": 1.0, "age_adult": 1.0, "men": 1.0,
        },
    ])
    with duckdb.connect() as connection:
        connection.register("base_controls", base)
        connection.register("growth_factors", growth)
        connection.register("target_weights", weights)
        report = allocate_commune_controls(
            connection,
            base_relation="base_controls",
            growth_relation="growth_factors",
            weights_relation="target_weights",
            variables=("ind", "age_child", "age_adult", "men"),
            age_variables=("age_child", "age_adult"),
        )
        allocated = connection.execute(
            """
            SELECT commune_code, sum(ind) AS ind,
                sum(age_child) AS age_child, sum(age_adult) AS age_adult,
                sum(men) AS men
            FROM _temporal_allocated
            GROUP BY commune_code ORDER BY commune_code
            """
        ).to_arrow_table().to_pylist()
        cells = connection.execute(
            "SELECT cell_id, ind FROM _temporal_target_cells ORDER BY cell_id"
        ).to_arrow_table().to_pylist()

    assert allocated == [
        {
            "commune_code": "a", "ind": 20.0, "age_child": 5.0,
            "age_adult": 15.0, "men": 6.0,
        },
        {
            "commune_code": "b", "ind": 20.0, "age_child": 10.0,
            "age_adult": 10.0, "men": 12.0,
        },
    ]
    assert cells == [{"cell_id": 1, "ind": 5.0}, {"cell_id": 2, "ind": 35.0}]
    assert report["age_adjusted_communes"] == 1
    assert report["age_adjustment_min"] == 1.0
    assert report["age_adjustment_max"] == pytest.approx(20 / 12)


def test_commune_allocation_rejects_positive_totals_without_target_weights() -> None:
    from landgrid.origins.temporal import allocate_commune_controls

    with duckdb.connect() as connection:
        connection.register(
            "base_controls",
            pa.Table.from_pylist([{"commune_code": "a", "ind": 1.0}]),
        )
        connection.register(
            "growth_factors",
            pa.Table.from_pylist([{"commune_code": "a", "ind": 1.0}]),
        )
        connection.register(
            "target_weights",
            pa.Table.from_pylist([{"cell_id": 1, "commune_code": "a", "ind": 0.0}]),
        )
        with pytest.raises(ValueError, match="zero target weights"):
            allocate_commune_controls(
                connection,
                base_relation="base_controls",
                growth_relation="growth_factors",
                weights_relation="target_weights",
                variables=("ind",),
                age_variables=(),
            )


def test_derives_approved_census_age_bands() -> None:
    from landgrid.origins.temporal import derive_age_measures

    derived = derive_age_measures({
        "under_15": 100.0,
        "age_6_10": 20.0,
        "age_11_14": 30.0,
        "age_15_17": 15.0,
        "age_18_24": 40.0,
        "age_25_39": 50.0,
        "age_40_54": 60.0,
        "age_55_64": 70.0,
        "age_65_79": 80.0,
        "age_80p": 90.0,
    })
    assert derived["age_0_5"] == 50.0
    assert derived["age_11_17"] == 45.0
    assert derived["age_18_24"] == 40.0
    assert derived["age_25_39"] == 50.0


def test_growth_factors_use_age_and_denominator_fallbacks() -> None:
    from landgrid.origins.temporal import calculate_growth_factors

    growth, fallbacks = calculate_growth_factors(
        {"individuals": 100.0, "households": 40.0, "age_0_5": 0.0},
        {"individuals": 110.0, "households": 50.0, "age_0_5": 8.0},
        variables=("ind", "ind_0_3", "log_soc", "ind_snv"),
        measure_by_variable={
            "ind": "individuals",
            "ind_0_3": "age_0_5",
            "log_soc": None,
            "ind_snv": None,
        },
        denominator_by_variable={
            "ind": "households",
            "ind_0_3": "individuals",
            "log_soc": "households",
            "ind_snv": "individuals",
        },
        observed_years=2,
        projected_years=2,
    )
    assert growth == pytest.approx({
        "ind": 1.1,
        "ind_0_3": 1.1,
        "log_soc": 1.25,
        "ind_snv": 1.1,
    })
    assert fallbacks == {"age_to_individual": 1, "denominator": 2}


def test_individual_growth_uses_ff_fallback_when_census_base_is_zero() -> None:
    from landgrid.origins.temporal import calculate_growth_factors

    growth, fallbacks = calculate_growth_factors(
        {"individuals": 0.0, "households": 10.0},
        {"individuals": 5.0, "households": 12.0},
        variables=("ind",),
        measure_by_variable={"ind": "individuals"},
        denominator_by_variable={"ind": "households"},
        observed_years=6,
        projected_years=2,
        fallback_individual_growth=1.03,
    )
    assert growth == {"ind": 1.03}
    assert fallbacks == {"individual_from_ff": 1}


def test_missing_base_measure_can_fall_back_to_individual_growth() -> None:
    from landgrid.origins.temporal import calculate_growth_factors

    growth, fallbacks = calculate_growth_factors(
        {"individuals": 100.0, "households": 0.0},
        {"individuals": 110.0, "households": 5.0},
        variables=("men",),
        measure_by_variable={"men": "households"},
        denominator_by_variable={"men": "households"},
        observed_years=6,
        projected_years=2,
        fallback_missing_to_individual=True,
    )
    assert growth["men"] == pytest.approx((1.1) ** (1 / 3))
    assert fallbacks == {"measure_to_individual": 1}


def test_loads_year_specific_edges_from_cog_workbook(tmp_path) -> None:
    from landgrid.origins.temporal import load_cog_passage_edges

    workbook = BytesIO()
    with zipfile.ZipFile(workbook, "w") as archive:
        archive.writestr(
            "xl/workbook.xml",
            '<workbook xmlns="http://schemas.openxmlformats.org/'
            'spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/'
            'officeDocument/2006/relationships"><sheets><sheet name="COM" '
            'sheetId="1" r:id="rId1"/></sheets></workbook>',
        )
        archive.writestr(
            "xl/_rels/workbook.xml.rels",
            '<Relationships xmlns="http://schemas.openxmlformats.org/'
            'package/2006/relationships"><Relationship Id="rId1" '
            'Target="worksheets/sheet1.xml"/></Relationships>',
        )
        archive.writestr(
            "xl/sharedStrings.xml",
            '<sst xmlns="http://schemas.openxmlformats.org/'
            'spreadsheetml/2006/main"><si><t>NIVGEO</t></si>'
            '<si><t>CODGEO_2019</t></si><si><t>CODGEO_2021</t></si>'
            '<si><t>COM</t></si><si><t>01001</t></si><si><t>01002</t></si>'
            '<si><t>01003</t></si></sst>',
        )
        archive.writestr(
            "xl/worksheets/sheet1.xml",
            '<worksheet xmlns="http://schemas.openxmlformats.org/'
            'spreadsheetml/2006/main"><sheetData>'
            '<row r="6"><c r="A6" t="s"><v>0</v></c>'
            '<c r="B6" t="s"><v>1</v></c>'
            '<c r="C6" t="s"><v>2</v></c></row>'
            '<row r="7"><c r="A7" t="s"><v>3</v></c>'
            '<c r="B7" t="s"><v>4</v></c>'
            '<c r="C7" t="s"><v>4</v></c></row>'
            '<row r="8"><c r="A8" t="s"><v>3</v></c>'
            '<c r="B8" t="s"><v>5</v></c>'
            '<c r="C8" t="s"><v>6</v></c></row>'
            '<row r="9"><c r="A9" t="s"><v>3</v></c>'
            '<c r="B9" t="s"><v>5</v></c>'
            '<c r="C9" t="s"><v>4</v></c></row>'
            '</sheetData></worksheet>',
        )
    outer_path = tmp_path / "passage.zip"
    with zipfile.ZipFile(outer_path, "w") as outer:
        outer.writestr("passage.xlsx", workbook.getvalue())

    assert load_cog_passage_edges(
        outer_path, source_year=2019, target_year=2021
    ) == (("01001", "01001"), ("01002", "01001"), ("01002", "01003"))


def test_builds_stable_units_for_merges_splits_and_chains() -> None:
    from landgrid.origins.temporal import build_stable_growth_units

    units = build_stable_growth_units((
        ("old_a", "new_a"),
        ("old_b", "new_a"),
        ("old_c", "new_c1"),
        ("old_c", "new_c2"),
        ("old_chain", "bridge"),
        ("bridge", "new_chain"),
        ("old_d", "new_d"),
    ))
    assert units.code_to_unit["old_a"] == "new_a"
    assert units.code_to_unit["old_b"] == "new_a"
    assert units.code_to_unit["old_c"] == "new_c1|new_c2"
    assert units.code_to_unit["old_chain"] == "bridge|new_chain"
    assert units.code_to_unit["bridge"] == "bridge|new_chain"
    assert units.combined_units == {
        "new_a", "new_c1|new_c2", "bridge|new_chain",
    }


def test_aggregates_census_growth_over_stable_units_before_ratios() -> None:
    from landgrid.origins.temporal import build_unit_growth_factors

    source = pa.Table.from_pylist([
        {
            "commune_code": "old", "individuals": 10.0, "households": 4.0,
            "age_child": 3.0,
        },
    ])
    target = pa.Table.from_pylist([
        {
            "commune_code": "child_a", "individuals": 12.0, "households": 5.0,
            "age_child": 3.0,
        },
        {
            "commune_code": "child_b", "individuals": 18.0, "households": 7.0,
            "age_child": 6.0,
        },
    ])
    mapping = pa.Table.from_pylist([
        {"commune_code": "old", "unit_id": "unit"},
        {"commune_code": "child_a", "unit_id": "unit"},
        {"commune_code": "child_b", "unit_id": "unit"},
    ])
    with duckdb.connect() as connection:
        connection.register("census_source", source)
        connection.register("census_target", target)
        connection.register("code_units", mapping)
        report = build_unit_growth_factors(
            connection,
            source_relation="census_source",
            target_relation="census_target",
            code_units_relation="code_units",
            variables=("ind", "men", "age_child", "ind_snv"),
            measure_by_variable={
                "ind": "individuals",
                "men": "households",
                "age_child": "age_child",
                "ind_snv": None,
            },
            denominator_by_variable={
                "ind": "households",
                "men": "households",
                "age_child": "individuals",
                "ind_snv": "individuals",
            },
            observed_years=2,
            projected_years=2,
        )
        factors = connection.execute(
            "SELECT * FROM _temporal_growth_factors"
        ).to_arrow_table().to_pylist()

    assert factors == [{
        "unit_id": "unit",
        "ind": 3.0,
        "men": 3.0,
        "age_child": 3.0,
        "ind_snv": 3.0,
    }]
    assert report["matched_growth_units"] == 1


def test_writes_temporal_origins_for_two_communes(tmp_path) -> None:
    from landgrid.origins.temporal import (
        build_unit_growth_factors,
        write_temporal_product,
    )

    with duckdb.connect() as connection:
        connection.register(
            "base_controls",
            pa.Table.from_pylist([
                {
                    "commune_code": "a", "ind": 10.0, "ind_0_3": 3.0,
                    "ind_4_5": 3.0, "men": 5.0,
                },
                {
                    "commune_code": "b", "ind": 20.0, "ind_0_3": 10.0,
                    "ind_4_5": 10.0, "men": 12.0,
                },
            ]),
        )
        connection.register(
            "census_2015",
            pa.Table.from_pylist([
                {
                    "commune_code": "a", "individuals": 90.0,
                    "households": 100.0, "age_0_5": 50.0,
                },
                {
                    "commune_code": "b", "individuals": 100.0,
                    "households": 100.0, "age_0_5": 50.0,
                },
            ]),
        )
        connection.register(
            "census_2021",
            pa.Table.from_pylist([
                {
                    "commune_code": "a", "individuals": 120.0,
                    "households": 110.0, "age_0_5": 50.0,
                },
                {
                    "commune_code": "b", "individuals": 100.0,
                    "households": 100.0, "age_0_5": 50.0,
                },
            ]),
        )
        connection.register(
            "code_units",
            pa.Table.from_pylist([
                {"commune_code": "a", "unit_id": "a"},
                {"commune_code": "b", "unit_id": "b"},
            ]),
        )
        growth_report = build_unit_growth_factors(
            connection,
            source_relation="census_2015",
            target_relation="census_2021",
            code_units_relation="code_units",
            variables=("ind", "ind_0_3", "ind_4_5", "men"),
            measure_by_variable={
                "ind": "individuals",
                "ind_0_3": "age_0_5",
                "ind_4_5": "age_0_5",
                "men": "households",
            },
            denominator_by_variable={
                "ind": "households",
                "ind_0_3": "individuals",
                "ind_4_5": "individuals",
                "men": "households",
            },
            observed_years=6,
            projected_years=2,
        )
        connection.execute(
            """
            CREATE TEMP TABLE growth_factors AS
            SELECT unit_id AS commune_code, * EXCLUDE (unit_id)
            FROM _temporal_growth_factors
            """
        )
        connection.register(
            "target_weights",
            pa.Table.from_pylist([
                {
                    "cell_id": 1, "commune_code": "a", "ind": 1.0,
                    "ind_0_3": 1.0, "ind_4_5": 3.0, "men": 1.0,
                },
                {
                    "cell_id": 2, "commune_code": "a", "ind": 3.0,
                    "ind_0_3": 3.0, "ind_4_5": 1.0, "men": 3.0,
                },
                {
                    "cell_id": 3, "commune_code": "b", "ind": 1.0,
                    "ind_0_3": 1.0, "ind_4_5": 1.0, "men": 1.0,
                },
                {
                    "cell_id": 4, "commune_code": "b", "ind": 3.0,
                    "ind_0_3": 1.0, "ind_4_5": 3.0, "men": 3.0,
                },
            ]),
        )
        connection.register(
            "target_cells",
            pa.Table.from_pylist([
                {"cell_id": 1, "natural_cell_id": "a", "natural_cell_size_m": 400},
                {"cell_id": 2, "natural_cell_id": "a", "natural_cell_size_m": 400},
                {"cell_id": 3, "natural_cell_id": "b", "natural_cell_size_m": 400},
                {"cell_id": 4, "natural_cell_id": "b", "natural_cell_size_m": 400},
            ]),
        )
        output = tmp_path / "origins.parquet"
        summary = tmp_path / "origins.json"
        report = write_temporal_product(
            connection,
            base_relation="base_controls",
            growth_relation="growth_factors",
            weights_relation="target_weights",
            target_cells_relation="target_cells",
            variables=("ind", "ind_0_3", "ind_4_5", "men"),
            age_variables=("ind_0_3", "ind_4_5"),
            output_path=output,
            summary_path=summary,
            variant="a",
        )
        rows = connection.execute(
            "SELECT * FROM read_parquet(?) ORDER BY cell_id", [str(output)]
        ).to_arrow_table().to_pylist()

    assert [row["cell_id"] for row in rows] == [1, 2, 3, 4]
    expected_individuals = 10 * (120 / 90) ** (1 / 3) + 20
    expected_households = 5 * (110 / 100) ** (1 / 3) + 12
    assert sum(row["ind"] for row in rows) == pytest.approx(expected_individuals)
    assert sum(row["ind_0_3"] + row["ind_4_5"] for row in rows) == pytest.approx(
        expected_individuals
    )
    assert sum(row["men"] for row in rows) == pytest.approx(expected_households)
    assert report["totals"]["ind"] == pytest.approx(expected_individuals)
    assert growth_report["matched_growth_units"] == 2
    assert report["unmatched_communes"] == {
        "base": 0, "target": 0,
    }
    written_summary = json.loads(summary.read_text(encoding="utf-8"))
    assert written_summary["totals"]["ind"] == pytest.approx(expected_individuals)
    assert written_summary["age_margin_adjustment"]["adjusted_units"] == 1
    cell_distribution = written_summary["age_margin_adjustment"][
        "cell_distribution"
    ]
    assert cell_distribution["median"] == pytest.approx(1.0)
    assert cell_distribution["deciles"]["p10"] == pytest.approx(1.0)
    assert cell_distribution["below_0_5"] == 0
    assert cell_distribution["above_2"] == 0


def test_temporal_report_aggregates_natural_and_equal_split_cells(tmp_path) -> None:
    from landgrid.origins.temporal import (
        _temporal_equal_split_summary,
        _temporal_natural_metrics,
        _temporal_pilot_commune_counts,
    )

    natural_id = "CRS3035RES400mN0E0"
    predictions = tmp_path / "predictions.parquet"
    pq.write_table(pa.Table.from_pylist([{
        "cell_id": 1,
        "natural_cell_id": natural_id,
        "natural_cell_size_m": 400,
        "ind": 12.0,
        "men": 5.0,
        "ind_0_3": 2.0,
        "ind_4_5": 1.0,
        "ind_6_10": 2.0,
        "ind_11_17": 1.0,
        "ind_65_79": 3.0,
        "ind_80p": 3.0,
    }]), predictions)
    natural = tmp_path / "natural.csv"
    natural.write_text(
        "idcar_nat,tmaille,ind,men,ind_0_3,ind_4_5,ind_6_10,"
        "ind_11_17,ind_65_79,ind_80p\n"
        f"{natural_id},400,10,4,1,1,2,2,2,1\n",
        encoding="utf-8",
    )
    communes = tmp_path / "cell_communes.parquet"
    pq.write_table(pa.Table.from_pylist([
        {"cell_id": 1, "idcom": "01001", "main_residences": 0.0},
        {"cell_id": 1, "idcom": "01002", "main_residences": 0.0},
    ]), communes)
    reference = tmp_path / "reference.csv"
    reference.write_text(
        "idcar_nat,lcog_geo\n"
        f'{natural_id},"01001,01002"\n'
        "CRS3035RES400mN400E0,02001\n",
        encoding="utf-8",
    )
    census = tmp_path / "census.csv"
    census.write_text(
        "CODGEO;P21_PMEN\n01001;1\n01003;1\n02001;1\n",
        encoding="utf-8",
    )

    with duckdb.connect() as connection:
        natural_metrics = _temporal_natural_metrics(
            connection, predictions, natural
        )
        split_summary = _temporal_equal_split_summary(
            connection, predictions, communes
        )
        commune_counts = _temporal_pilot_commune_counts(
            connection,
            reference,
            census,
            "CODGEO",
            ";",
            predictions,
        )

    individuals = next(
        row for row in natural_metrics if row["variable"] == "individuals"
    )
    assert individuals["cell_count"] == 1
    assert individuals["mean_absolute_error"] == pytest.approx(2.0)
    assert individuals["ratio"] == pytest.approx(1.2)
    assert split_summary == {
        "cells": 1, "communes": 2, "households": 5.0, "individuals": 12.0,
    }
    assert commune_counts == {
        "pilot_communes": 2,
        "matched_pilot_communes": 1,
        "unmatched_pilot_communes": 1,
        "outside_pilot_communes": 2,
    }
