import csv
import json
import zipfile
from dataclasses import replace
from io import BytesIO, StringIO
from pathlib import Path

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import yaml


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


def test_commune_allocation_identifies_invalid_weight_columns() -> None:
    from landgrid.origins.temporal import allocate_commune_controls

    with duckdb.connect() as connection:
        connection.register(
            "base", pa.Table.from_pylist([{"commune_code": "a", "ind": 1.0}])
        )
        connection.register(
            "growth", pa.Table.from_pylist([{"commune_code": "a", "ind": 1.0}])
        )
        connection.register(
            "weights",
            pa.Table.from_pylist([{
                "cell_id": 1, "commune_code": "a", "ind": "not-a-number",
            }]),
        )
        with pytest.raises(ValueError, match=r"weights.*1 rows; columns: ind: 1"):
            allocate_commune_controls(
                connection,
                base_relation="base",
                growth_relation="growth",
                weights_relation="weights",
                variables=("ind",),
                age_variables=(),
            )


def test_200m_natural_cell_control_uses_residence_weighted_growth() -> None:
    from landgrid.origins.temporal import allocate_natural_controls

    natural_cell_id = "CRS3035RES200mN0E0"
    with duckdb.connect() as connection:
        connection.register(
            "base",
            pa.Table.from_pylist([{
                "cell_id": 1, "natural_cell_id": natural_cell_id,
                "ind": 40.0, "men": 20.0,
            }]),
        )
        connection.register(
            "base_communes",
            pa.Table.from_pylist([
                {
                    "cell_id": 1, "idcom": "01001", "growth_unit": "a",
                    "main_residences": 1.0,
                },
                {
                    "cell_id": 1, "idcom": "01002", "growth_unit": "a",
                    "main_residences": 2.0,
                },
                {
                    "cell_id": 1, "idcom": "01003", "growth_unit": "b",
                    "main_residences": 1.0,
                },
            ]),
        )
        connection.register(
            "growth",
            pa.Table.from_pylist([
                {"commune_code": "a", "ind": 1.2, "men": 1.5},
                {"commune_code": "b", "ind": 2.4, "men": 0.5},
            ]),
        )
        report = allocate_natural_controls(
            connection,
            base_relation="base",
            base_cell_communes_relation="base_communes",
            growth_relation="growth",
            variables=("ind", "men"),
        )
        target = connection.execute(
            "SELECT * FROM _temporal_natural_controls"
        ).to_arrow_table().to_pylist()

    assert target == [{
        "natural_cell_id": natural_cell_id,
        "natural_cell_size_m": 200,
        "ind": 60.0,
        "men": 25.0,
    }]
    assert report == {
        "natural_cells": 1,
        "equal_growth_weight_cells": 0,
        "department_growth_units": 0,
        "national_growth_units": 0,
        "department_growth_cells": 0,
        "national_growth_cells": 0,
        "department_by_commune_cells": 0,
        "department_by_centre_cells": 0,
        "department_by_nearest_cells": 0,
    }


def test_natural_cell_without_commune_takes_department_growth() -> None:
    from landgrid.origins.temporal import allocate_natural_controls

    with duckdb.connect() as connection:
        connection.register(
            "base",
            pa.Table.from_pylist([
                {"cell_id": 1, "natural_cell_id": "CRS3035RES200mN0E0",
                 "ind": 10.0},
                {"cell_id": 2, "natural_cell_id": "CRS3035RES1000mN0E0",
                 "ind": 10.0},
                {"cell_id": 3, "natural_cell_id": "CRS3035RES1000mN0E0",
                 "ind": 10.0},
                {"cell_id": 4, "natural_cell_id": "CRS3035RES1000mN0E0",
                 "ind": 10.0},
            ]),
        )
        connection.register(
            "base_communes",
            pa.Table.from_pylist([
                {"cell_id": 1, "idcom": "01001", "growth_unit": "01001",
                 "main_residences": 3.0},
                {"cell_id": 99, "idcom": "01002", "growth_unit": "01002",
                 "main_residences": 1.0},
                {"cell_id": 98, "idcom": "02001", "growth_unit": "02001",
                 "main_residences": 5.0},
            ]),
        )
        connection.register(
            "department_cells",
            pa.Table.from_pylist([
                {"cell_id": 2, "idcom": "01002"},
                {"cell_id": 3, "idcom": "01001"},
                {"cell_id": 4, "idcom": "02001"},
            ]),
        )
        connection.register(
            "growth",
            pa.Table.from_pylist([
                {"commune_code": "01001", "ind": 2.0},
                {"commune_code": "01002", "ind": 4.0},
                {"commune_code": "02001", "ind": 9.0},
            ]),
        )
        kwargs = dict(
            base_relation="base",
            base_cell_communes_relation="base_communes",
            growth_relation="growth",
            variables=("ind",),
        )
        with pytest.raises(ValueError, match="lack commune growth weights"):
            allocate_natural_controls(connection, **kwargs)
        report = allocate_natural_controls(
            connection, department_cells_relation="department_cells", **kwargs
        )
        controls = {
            row["natural_cell_id"]: row["ind"]
            for row in connection.execute(
                "SELECT * FROM _temporal_natural_controls"
            ).to_arrow_table().to_pylist()
        }

    # Department 01 holds two of three cells; its growth is residence-weighted.
    assert controls["CRS3035RES1000mN0E0"] == pytest.approx(30.0 * 2.5)
    assert controls["CRS3035RES200mN0E0"] == pytest.approx(10.0 * 2.0)
    assert report["department_growth_cells"] == 1
    assert report["department_by_commune_cells"] == 1


def _natural_fixture(connection: duckdb.DuckDBPyConnection) -> None:
    connection.register(
        "base",
        pa.Table.from_pylist([
            {"cell_id": 1, "natural_cell_id": "CRS3035RES200mN2500000E3500000",
             "ind": 10.0},
            {"cell_id": 2, "natural_cell_id": "CRS3035RES200mN2600000E3500000",
             "ind": 10.0},
            {"cell_id": 3, "natural_cell_id": "CRS3035RES200mN2700000E3500000",
             "ind": 10.0},
            {"cell_id": 4, "natural_cell_id": "CRS3035RES200mN2800000E3500000",
             "ind": 10.0},
        ]),
    )
    connection.register(
        "base_communes",
        pa.Table.from_pylist([
            {"cell_id": 1, "idcom": "13201", "growth_unit": "13055",
             "main_residences": 1.0},
            {"cell_id": 90, "idcom": "01001", "growth_unit": "01001",
             "main_residences": 3.0},
            {"cell_id": 91, "idcom": "02001", "growth_unit": "02001",
             "main_residences": 1.0},
        ]),
    )
    connection.register(
        "department_cells", pa.Table.from_pylist([
            {"cell_id": 2, "idcom": "13203"},
        ]),
    )
    connection.register(
        "growth",
        pa.Table.from_pylist([
            {"commune_code": "13055", "ind": 2.0},
            {"commune_code": "01001", "ind": 3.0},
            {"commune_code": "02001", "ind": 5.0},
        ]),
    )
    connection.register(
        "department_growth",
        pa.Table.from_pylist([
            {"department": "13", "ind": 7.0},
            {"department": "69", "ind": 11.0},
            {"department": "01", "ind": 3.0},
        ]),
    )


    for name in ("base", "base_communes"):
        connection.execute(f"CREATE TABLE {name}_t AS SELECT * FROM {name}")
        connection.unregister(name)
        connection.execute(f"ALTER TABLE {name}_t RENAME TO {name}")


def _contours(connection: duckdb.DuckDBPyConnection, centres: dict) -> str:
    connection.execute("LOAD spatial")
    rows = []
    for department, (north, east, radius) in centres.items():
        rows.append(
            "SELECT ? AS departement, ST_Buffer(ST_Transform(ST_Point(?, ?), "
            f"'EPSG:3035', 'EPSG:4326', always_xy := true), {radius}) AS geom"
        )
    connection.execute(
        "CREATE TEMP TABLE contours AS " + " UNION ALL ".join(rows),
        [
            value
            for department, (north, east, _) in centres.items()
            for value in (department, east, north)
        ],
    )
    return "contours"


def test_natural_growth_falls_back_through_the_department_chain() -> None:
    from landgrid.origins.temporal import allocate_natural_controls

    with duckdb.connect() as connection:
        _natural_fixture(connection)
        contours = _contours(connection, {
            "03": (2700100.0, 3500100.0, 0.01),
            "04": (2805100.0, 3500100.0, 0.01),
        })
        connection.register(
            "growth",
            pa.Table.from_pylist([
                {"commune_code": "13055", "ind": 2.0},
                {"commune_code": "01001", "ind": 3.0},
                {"commune_code": "03001", "ind": 4.0},
                {"commune_code": "04001", "ind": 6.0},
            ]),
        )
        connection.execute(
            "INSERT INTO base_communes VALUES "
            "(80, '03001', '03001', 1), (81, '04001', '04001', 1)"
        )
        report = allocate_natural_controls(
            connection,
            base_relation="base",
            base_cell_communes_relation="base_communes",
            growth_relation="growth",
            variables=("ind",),
            department_cells_relation="department_cells",
            contours_expression=contours,
            max_nearest_share=1.0,
        )
        controls = {
            row["natural_cell_id"][-16:]: row["ind"]
            for row in connection.execute(
                "SELECT * FROM _temporal_natural_controls"
            ).to_arrow_table().to_pylist()
        }

    assert report["department_by_commune_cells"] == 1
    assert report["department_by_centre_cells"] == 1
    assert report["department_by_nearest_cells"] == 1
    assert controls["N2600000E3500000"] == pytest.approx(10 * 2.0)
    assert controls["N2700000E3500000"] == pytest.approx(10 * 4.0)
    assert controls["N2800000E3500000"] == pytest.approx(10 * 6.0)


def test_natural_growth_rejects_large_nearest_department_share() -> None:
    from landgrid.origins.temporal import allocate_natural_controls

    with duckdb.connect() as connection:
        _natural_fixture(connection)
        contours = _contours(connection, {"03": (2790000.0, 3600000.0, 0.01)})
        connection.register(
            "growth",
            pa.Table.from_pylist([
                {"commune_code": "13055", "ind": 2.0},
                {"commune_code": "03001", "ind": 4.0},
            ]),
        )
        connection.execute(
            "INSERT INTO base_communes VALUES (80, '03001', '03001', 1)"
        )
        connection.execute(
            "INSERT INTO base VALUES "
            "(80, 'CRS3035RES200mN2000000E3000000', 10.0)"
        )
        with pytest.raises(ValueError, match="more than 1%"):
            allocate_natural_controls(
                connection,
                base_relation="base",
                base_cell_communes_relation="base_communes",
                growth_relation="growth",
                variables=("ind",),
                department_cells_relation="department_cells",
                contours_expression=contours,
            )


def test_growth_unit_without_census_factor_takes_department_growth() -> None:
    from landgrid.origins.temporal import allocate_natural_controls

    with duckdb.connect() as connection:
        connection.register("base", pa.Table.from_pylist([
            {"cell_id": 1, "natural_cell_id": "CRS3035RES200mN0E0",
             "ind": 10.0},
        ]))
        connection.register("base_communes", pa.Table.from_pylist([
            {"cell_id": 1, "idcom": "16001", "growth_unit": "16001",
             "main_residences": 1.0},
            {"cell_id": 1, "idcom": "16002", "growth_unit": "16002",
             "main_residences": 1.0},
        ]))
        connection.register("growth", pa.Table.from_pylist([
            {"commune_code": "16001", "ind": 2.0},
        ]))
        connection.register("department_growth", pa.Table.from_pylist([
            {"department": "16", "ind": 4.0},
        ]))
        kwargs = dict(
            base_relation="base", base_cell_communes_relation="base_communes",
            growth_relation="growth", variables=("ind",),
        )
        with pytest.raises(ValueError, match="lack growth factors"):
            allocate_natural_controls(connection, **kwargs)
        report = allocate_natural_controls(
            connection, department_growth_relation="department_growth", **kwargs
        )
        value = connection.execute(
            "SELECT ind FROM _temporal_natural_controls"
        ).fetchone()[0]

    assert report["department_growth_units"] == 1
    assert value == pytest.approx(10 * 3.0)


def test_missing_neighbour_unit_uses_national_census_department_then_national() -> None:
    from landgrid.origins.temporal import (
        allocate_natural_controls,
        build_unit_growth_factors,
    )

    with duckdb.connect() as connection:
        connection.execute("""
            CREATE TABLE source AS SELECT * FROM (VALUES
              ('25001', 100.0), ('39001', 100.0)
            ) t(commune_code, individuals);
            CREATE TABLE target AS SELECT * FROM (VALUES
              ('25001', 110.0), ('39001', 200.0)
            ) t(commune_code, individuals);
            CREATE TABLE mapping AS
            SELECT '25001' commune_code, '25001' unit_id;
            CREATE TABLE base AS SELECT * FROM (VALUES
              (1, 'CRS3035RES200mN0E0', 10.0),
              (2, 'CRS3035RES200mN0E200', 10.0),
              (3, 'CRS3035RES200mN0E400', 10.0),
              (4, 'CRS3035RES200mN0E600', 10.0)
            ) t(cell_id, natural_cell_id, ind);
            CREATE TABLE base_communes AS SELECT * FROM (VALUES
              (1, '25001', '25001', 1.0),
              (2, '39001', '39001', 1.0),
              (3, '99001', '99001', 1.0)
            ) t(cell_id, idcom, growth_unit, main_residences);
            CREATE TABLE department_cells AS
            SELECT 4 cell_id, '38001' idcom;
        """)
        build_unit_growth_factors(
            connection,
            source_relation="source", target_relation="target",
            code_units_relation="mapping", variables=("ind",),
            measure_by_variable={"ind": "individuals"},
            denominator_by_variable={"ind": "individuals"},
            observed_years=2, projected_years=2, min_growth_count=50,
        )
        connection.execute("""
            CREATE TABLE growth AS
            SELECT unit_id commune_code, ind FROM _temporal_growth_factors
        """)
        report = allocate_natural_controls(
            connection, base_relation="base",
            base_cell_communes_relation="base_communes",
            growth_relation="growth", variables=("ind",),
            department_growth_relation="_temporal_department_growth_factors",
            national_growth_relation="_temporal_national_growth_factors",
            department_cells_relation="department_cells",
        )
        factors = dict(connection.execute(
            "SELECT natural_cell_id, ind FROM _temporal_natural_controls"
        ).fetchall())

    assert factors["CRS3035RES200mN0E0"] == pytest.approx(11)
    assert factors["CRS3035RES200mN0E200"] == pytest.approx(20)
    assert factors["CRS3035RES200mN0E400"] == pytest.approx(15.5)
    assert factors["CRS3035RES200mN0E600"] == pytest.approx(15.5)
    assert report["department_growth_units"] == 1
    assert report["national_growth_units"] == 1
    assert report["national_growth_cells"] == 1


def test_missing_unit_uses_national_growth_per_measure_and_rejects_invalid() -> None:
    from landgrid.origins.temporal import allocate_natural_controls

    with duckdb.connect() as connection:
        connection.execute("""
            CREATE TABLE base AS SELECT 1 cell_id,
                'CRS3035RES200mN0E0' natural_cell_id, 10.0 ind, 10.0 men;
            CREATE TABLE base_communes AS SELECT 1 cell_id, '39001' idcom,
                '39001' growth_unit, 1.0 main_residences;
            CREATE TABLE growth AS SELECT '25001' commune_code, 1.0 ind, 1.0 men;
            CREATE TABLE department_growth AS SELECT '39' department,
                2.0 ind, NULL::DOUBLE men;
            CREATE TABLE national_growth AS SELECT 1.5 ind, 1.25 men;
        """)
        kwargs = dict(
            base_relation="base", base_cell_communes_relation="base_communes",
            growth_relation="growth", variables=("ind", "men"),
            department_growth_relation="department_growth",
            national_growth_relation="national_growth",
        )
        report = allocate_natural_controls(connection, **kwargs)
        assert connection.execute(
            "SELECT ind, men FROM _temporal_natural_controls"
        ).fetchone() == pytest.approx((20.0, 12.5))
        assert report["national_growth_units"] == 1
        connection.execute("UPDATE national_growth SET men = NULL")
        with pytest.raises(ValueError, match="invalid natural-cell growth"):
            allocate_natural_controls(connection, **kwargs)


def test_natural_growth_mixed_fallbacks_for_all_variables() -> None:
    from landgrid.origins.composition import (
        AGE_VARIABLES,
        DIRECT_WEIGHTS,
        REGRESSION_VARIABLES,
    )
    from landgrid.origins.temporal import allocate_natural_controls

    variables = tuple(dict.fromkeys((
        "ind", *AGE_VARIABLES, "men", *DIRECT_WEIGHTS, *REGRESSION_VARIABLES,
    )))
    with duckdb.connect() as connection:
        connection.register("base", pa.Table.from_pylist([
            {"cell_id": i, "natural_cell_id": f"CRS3035RES200mN0E{i * 200}",
             **{name: 10.0 for name in variables}}
            for i in range(3)
        ]))
        connection.register("base_communes", pa.Table.from_pylist([
            {"cell_id": i, "idcom": code, "growth_unit": code,
             "main_residences": 1.0}
            for i, code in enumerate(("25001", "39001", "99001"))
        ]))
        connection.register("growth", pa.Table.from_pylist([
            {"commune_code": "25001", **{name: 1.1 for name in variables}},
        ]))
        connection.register("department_growth", pa.Table.from_pylist([
            {"department": "39", **{name: 1.2 for name in variables}},
        ]))
        connection.register("national_growth", pa.Table.from_pylist([
            {name: 1.3 for name in variables},
        ]))
        report = allocate_natural_controls(
            connection, base_relation="base",
            base_cell_communes_relation="base_communes",
            growth_relation="growth", variables=variables,
            department_growth_relation="department_growth",
            national_growth_relation="national_growth",
        )
        result = connection.execute(
            "SELECT * FROM _temporal_natural_controls ORDER BY natural_cell_id"
        ).fetch_arrow_table().to_pylist()
    assert report["department_growth_units"] == report["national_growth_units"] == 1
    for row, expected in zip(result, (11.0, 12.0, 13.0), strict=True):
        for name in variables:
            assert row[name] == pytest.approx(expected)


def test_national_growth_uses_paired_complete_census_units() -> None:
    from landgrid.origins.temporal import (
        allocate_natural_controls,
        build_unit_growth_factors,
    )

    with duckdb.connect() as connection:
        connection.execute("""
            CREATE TABLE source AS SELECT * FROM (VALUES
                ('25001',100.0,50.0), ('38001',100.0,50.0),
                ('39001',100.0,NULL), ('39002',100.0,50.0)
            ) t(commune_code, individuals, households);
            CREATE TABLE target AS SELECT * FROM (VALUES
                ('25001',110.0,60.0), ('38001',120.0,55.0),
                ('39001',100.0,50.0), ('39002',200.0,90.0)
            ) t(commune_code, individuals, households);
            CREATE TABLE mapping AS
            SELECT commune_code, commune_code unit_id FROM target;
            CREATE TABLE base AS SELECT * FROM (VALUES
                (1, 'CRS3035RES200mN0E0', 10.0, 10.0),
                (2, 'CRS3035RES200mN0E200', 10.0, 10.0),
                (3, 'CRS3035RES200mN0E400', 10.0, 10.0),
                (4, 'CRS3035RES200mN0E600', 10.0, 10.0)
            ) t(cell_id, natural_cell_id, ind, men);
            CREATE TABLE base_communes AS SELECT * FROM (VALUES
                (1, '25001', '25001', 1.0), (2, '38003', '38003', 1.0),
                (3, '39003', '39003', 1.0), (4, '99001', '99001', 1.0)
            ) t(cell_id, idcom, growth_unit, main_residences);
        """)
        build_unit_growth_factors(
            connection, source_relation="source", target_relation="target",
            code_units_relation="mapping", variables=("ind", "men"),
            measure_by_variable={"ind": "individuals", "men": "households"},
            denominator_by_variable={"ind": "individuals", "men": "households"},
            observed_years=2, projected_years=2, min_growth_count=50,
            fallback_missing_to_individual=True,
        )
        connection.execute("""
            CREATE TABLE growth AS
            SELECT unit_id commune_code, ind, men FROM _temporal_growth_factors
        """)
        report = allocate_natural_controls(
            connection, base_relation="base",
            base_cell_communes_relation="base_communes",
            growth_relation="growth", variables=("ind", "men"),
            department_growth_relation="_temporal_department_growth_factors",
            national_growth_relation="_temporal_national_growth_factors",
        )
        rows = connection.execute(
            "SELECT ind, men FROM _temporal_natural_controls ORDER BY natural_cell_id"
        ).fetchall()
    assert rows[0] == pytest.approx((11, 12))
    assert rows[1] == pytest.approx((12, 11))
    assert rows[2] == pytest.approx((15, 10 * 205 / 150))
    assert rows[3] == pytest.approx((10 * 530 / 400, 10 * 205 / 150))
    assert report["department_growth_units"] == 1
    assert report["national_growth_units"] == 2


def test_national_growth_pairs_stable_units_and_ignores_empty_census_rows() -> None:
    from landgrid.origins.temporal import build_unit_growth_factors

    with duckdb.connect() as connection:
        connection.execute("""
            CREATE TABLE source AS SELECT * FROM (VALUES
                ('30001',100.0), ('30002',NULL), ('25001',100.0)
            ) t(commune_code, individuals);
            CREATE TABLE target AS SELECT * FROM (VALUES
                ('30002',120.0), ('25001',110.0)
            ) t(commune_code, individuals);
            CREATE TABLE mapping AS SELECT * FROM (VALUES
                ('30001','30002'), ('30002','30002')
            ) t(commune_code, unit_id);
        """)
        build_unit_growth_factors(
            connection, source_relation="source", target_relation="target",
            code_units_relation="mapping", variables=("ind",),
            measure_by_variable={"ind": "individuals"},
            denominator_by_variable={"ind": "individuals"},
            observed_years=2, projected_years=2, min_growth_count=50,
        )
        national = connection.execute(
            "SELECT ind FROM _temporal_national_growth_factors"
        ).fetchone()[0]
    assert national == pytest.approx(230 / 200)


def test_invalid_growth_reports_variable_and_category(
    caplog: pytest.LogCaptureFixture,
) -> None:
    from landgrid.origins.temporal import allocate_natural_controls

    with duckdb.connect() as connection:
        connection.execute("""
            CREATE TABLE base AS SELECT 1 cell_id,
                'CRS3035RES200mN0E0' natural_cell_id, 10.0 ind, 10.0 men;
            CREATE TABLE base_communes AS SELECT 1 cell_id, '39001' idcom,
                '39001' growth_unit, 1.0 main_residences;
            CREATE TABLE growth AS SELECT '25001' commune_code, 1.0 ind, 1.0 men;
            CREATE TABLE department_growth AS SELECT '39' department,
                2.0 ind, NULL::DOUBLE men;
            CREATE TABLE national_growth AS SELECT 1.5 ind, NULL::DOUBLE men;
        """)
        with pytest.raises(ValueError, match=r"men.*null.*1"):
            allocate_natural_controls(
                connection, base_relation="base",
                base_cell_communes_relation="base_communes", growth_relation="growth",
                variables=("ind", "men"),
                department_growth_relation="department_growth",
                national_growth_relation="national_growth",
            )
    assert "men: null=1" in caplog.text


def test_natural_controls_reject_duplicate_cell_commune_rows() -> None:
    from landgrid.origins.temporal import allocate_natural_controls

    with duckdb.connect() as connection:
        connection.register(
            "base",
            pa.Table.from_pylist([{
                "cell_id": 1, "natural_cell_id": "CRS3035RES200mN0E0",
                "ind": 10.0,
            }]),
        )
        connection.register(
            "base_communes",
            pa.Table.from_pylist([
                {"cell_id": 1, "idcom": "01001", "growth_unit": "a",
                 "main_residences": 1.0},
                {"cell_id": 1, "idcom": "01001", "growth_unit": "b",
                 "main_residences": 2.0},
            ]),
        )
        connection.register(
            "growth",
            pa.Table.from_pylist([
                {"commune_code": "a", "ind": 1.0},
                {"commune_code": "b", "ind": 1.0},
            ]),
        )
        with pytest.raises(ValueError, match="duplicate base cell-commune"):
            allocate_natural_controls(
                connection,
                base_relation="base",
                base_cell_communes_relation="base_communes",
                growth_relation="growth",
                variables=("ind",),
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


def test_growth_diagnostics_are_scoped_to_run_units() -> None:
    from landgrid.origins.temporal import (
        _natural_downscale_fallback_cell_counts,
        build_unit_growth_factors,
    )

    source = pa.Table.from_pylist([
        {
            "commune_code": code,
            "individuals": individuals,
            "households": 10.0,
            "age_65_79": 5.0,
        }
        for code, individuals in (
            ("01001", 10.0),
            ("02002", 0.0),
            ("03003", 0.0),
            ("04004", 0.0),
        )
    ])
    target = pa.Table.from_pylist([
        {
            "commune_code": code,
            "individuals": 12.0,
            "households": 12.0,
            "age_65_79": age_65_79,
        }
        for code, age_65_79 in (
            ("01001", 6.0),
            ("02002", None),
            ("03003", None),
            ("04004", None),
        )
    ])
    code_units = pa.Table.from_pylist([
        {"commune_code": code, "unit_id": code}
        for code in ("01001", "02002", "03003", "04004")
    ])
    ff_fallback = pa.Table.from_pylist([
        {"unit_id": "02002", "fallback_individual_growth": 1.2},
        {"unit_id": "04004", "fallback_individual_growth": 1.1},
    ])
    run_units = pa.Table.from_pylist([
        {"unit_id": "01001"},
        {"unit_id": "02002"},
    ])

    with duckdb.connect() as connection:
        connection.register("census_source", source)
        connection.register("census_target", target)
        connection.register("code_units", code_units)
        connection.register("ff_fallback", ff_fallback)
        connection.register("run_units", run_units)
        report = build_unit_growth_factors(
            connection,
            source_relation="census_source",
            target_relation="census_target",
            code_units_relation="code_units",
            variables=("ind", "ind_65_79", "men"),
            measure_by_variable={
                "ind": "individuals",
                "ind_65_79": "age_65_79",
                "men": "households",
            },
            denominator_by_variable={
                "ind": "individuals",
                "ind_65_79": "individuals",
                "men": "households",
            },
            observed_years=2,
            projected_years=2,
            min_growth_count=50,
            fallback_relation="ff_fallback",
            fallback_missing_to_individual=True,
            scope_relation="run_units",
        )

    assert report["run_scope"] == {
        "matched_growth_units": 2,
        "incomplete_growth_units": 0,
        "individual_from_ff_units": 1,
        "fallback_to_individual_by_variable": {"ind_65_79": 1, "men": 0},
        "department_fallback_by_variable": {
            "ind": {"units": 1, "population_2021": 10.0, "missing_population_units": 0},
            "men": {"units": 2, "population_2021": 10.0, "missing_population_units": 0},
            "ind_65_79": {
                "units": 1, "population_2021": 10.0, "missing_population_units": 0,
            },
        },
    }
    assert report["national"] == {
        "matched_growth_units": 3,
        "incomplete_growth_units": 1,
        "individual_from_ff_units": 2,
        "fallback_to_individual_by_variable": {"ind_65_79": 2, "men": 0},
        "department_fallback_by_variable": {
            "ind": {"units": 1, "population_2021": 10.0, "missing_population_units": 0},
            "men": {"units": 4, "population_2021": 10.0, "missing_population_units": 0},
            "ind_65_79": {
                "units": 1, "population_2021": 10.0, "missing_population_units": 0,
            },
        },
    }
    assert _natural_downscale_fallback_cell_counts({
        "natural_200m": {"cells": 7},
        "main_residences": {"cells": 6},
        "dwellings": {"cells": 2},
        "filosofi_households": {"cells": 3},
    }) == {"dwellings": 2, "filosofi_households": 3}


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


@pytest.mark.parametrize("observed_years,projected_years", [(2, 2), (6, 2)])
def test_small_growth_counts_use_department_before_individuals(
    observed_years: int, projected_years: int
) -> None:
    from landgrid.origins.temporal import build_unit_growth_factors

    source = pa.Table.from_pylist([
        {"commune_code": "33001", "individuals": 100.0, "age_0_5": 1.8e-15},
        {"commune_code": "33002", "individuals": 200.0, "age_0_5": 100.0},
        {"commune_code": "33003", "individuals": 300.0, "age_0_5": 100.0},
    ])
    target = pa.Table.from_pylist([
        {"commune_code": "33001", "individuals": 120.0, "age_0_5": 4.0},
        {"commune_code": "33002", "individuals": 210.0, "age_0_5": 150.0},
        {"commune_code": "33003", "individuals": 330.0, "age_0_5": 246.0},
    ])
    mapping = pa.Table.from_pylist([
        {"commune_code": code, "unit_id": code}
        for code in ("33001", "33002")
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
            variables=("ind", "child"),
            measure_by_variable={"ind": "individuals", "child": "age_0_5"},
            denominator_by_variable={"ind": "individuals", "child": "individuals"},
            observed_years=observed_years,
            projected_years=projected_years,
            min_growth_count=50,
            population_2021_relation=(
                "census_source" if observed_years == 2 else "census_target"
            ),
        )
        factors = {
            unit: factor for unit, factor in connection.execute(
                "SELECT unit_id, child FROM _temporal_growth_factors"
            ).fetchall()
        }
        department_child = connection.execute(
            "SELECT department, child FROM _temporal_department_growth_factors"
        ).fetchall()
    exponent = projected_years / observed_years
    assert department_child == [("33", pytest.approx(2.0**exponent))]
    assert factors["33001"] == pytest.approx(2.0**exponent)
    assert factors["33002"] == pytest.approx(1.5**exponent)
    assert report["department_fallback_by_variable"]["child"] == {
        "units": 1,
        "population_2021": 100.0 if observed_years == 2 else 120.0,
        "missing_population_units": 0,
    }


def test_census_growth_summary_weights_counts_by_run_residences() -> None:
    from landgrid.origins.temporal import _temporal_census_growth_summary

    with duckdb.connect() as connection:
        connection.execute(
            "CREATE TEMP TABLE _temporal_growth_inputs AS SELECT * FROM (VALUES "
            "('33001', 100.0, 200.0), ('24001', 900.0, 900.0)) "
            "t(unit_id, source_individuals, target_individuals)"
        )
        connection.execute(
            "CREATE TEMP TABLE shares AS SELECT * FROM (VALUES "
            "('33001', 1.0), ('24001', 0.1)) t(unit_id, share)"
        )
        summary = _temporal_census_growth_summary(
            connection, measure="individuals", scope_relation="shares"
        )
    assert summary["source_total"] == pytest.approx(190.0)
    assert summary["target_total"] == pytest.approx(290.0)
    assert summary["factor"] == pytest.approx(290 / 190)


def test_growth_threshold_checks_both_derived_counts() -> None:
    from landgrid.origins.temporal import build_unit_growth_factors, derive_age_measures

    negative = derive_age_measures({
        "under_15": 9.0, "age_6_10": 5.0, "age_11_14": 5.0,
    })["age_0_5"]
    source = pa.Table.from_pylist([
        {"commune_code": code, "individuals": 100.0, "age_0_5": age}
        for code, age in (
            ("33001", 50.0), ("33002", 70.0), ("33003", negative),
            ("33004", 100.0),
        )
    ])
    target = pa.Table.from_pylist([
        {"commune_code": code, "individuals": 120.0, "age_0_5": age}
        for code, age in (
            ("33001", 50.0), ("33002", 49.0), ("33003", 100.0),
            ("33004", 150.0),
        )
    ])
    mapping = pa.Table.from_pylist([
        {"commune_code": code, "unit_id": code}
        for code in ("33001", "33002", "33003", "33004")
    ])
    with duckdb.connect() as connection:
        connection.register("source", source)
        connection.register("target", target)
        connection.register("mapping", mapping)
        report = build_unit_growth_factors(
            connection, source_relation="source", target_relation="target",
            code_units_relation="mapping", variables=("child",),
            measure_by_variable={"child": "age_0_5"},
            denominator_by_variable={"child": "individuals"},
            observed_years=2, projected_years=2, min_growth_count=50,
        )
        factors = dict(connection.execute(
            "SELECT unit_id, child FROM _temporal_growth_factors"
        ).fetchall())
    assert factors["33001"] == pytest.approx(1.0)
    assert factors["33002"] == pytest.approx(349 / 219)
    assert factors["33003"] == pytest.approx(349 / 219)
    assert report["department_fallback_by_variable"]["child"]["units"] == 2


def test_missing_unit_target_uses_department_growth() -> None:
    from landgrid.origins.temporal import build_unit_growth_factors

    with duckdb.connect() as connection:
        connection.execute(
            "CREATE TEMP TABLE source AS SELECT * FROM (VALUES "
            "('33001', 100.0), ('33002', 200.0)) t(commune_code, individuals)"
        )
        connection.execute(
            "CREATE TEMP TABLE target AS SELECT * FROM (VALUES "
            "('33002', 600.0)) t(commune_code, individuals)"
        )
        connection.execute(
            "CREATE TEMP TABLE mapping AS SELECT * FROM (VALUES "
            "('33001', '33001'), ('33002', '33002')) t(commune_code, unit_id)"
        )
        build_unit_growth_factors(
            connection, source_relation="source", target_relation="target",
            code_units_relation="mapping", variables=("ind",),
            measure_by_variable={"ind": "individuals"},
            denominator_by_variable={"ind": "individuals"},
            observed_years=2, projected_years=2, min_growth_count=50,
        )
        factors = dict(connection.execute(
            "SELECT unit_id, ind FROM _temporal_growth_factors"
        ).fetchall())
    assert factors["33001"] == pytest.approx(2.0)
    assert factors["33002"] == pytest.approx(3.0)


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
            min_growth_count=1,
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
            min_growth_count=50,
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


@pytest.mark.parametrize("variant", ["a", "b"])
@pytest.mark.parametrize("allocation", ["commune", "natural"])
def test_temporal_command_with_out_of_scope_ff_cells(
    tmp_path, variant, allocation
) -> None:
    from landgrid.origins.composition import AGE_VARIABLES, COVARIATES, DIRECT_WEIGHTS
    from landgrid.origins.temporal import main

    output = tmp_path / "interim"
    output.mkdir()
    natural, ff_natural, base, base_ff = [], [], [], []
    target_ff, communes, target_communes, reference = [], [], [], []
    for zone_index in range(2):
        zone = f"CRS3035RES400mN{zone_index * 400}E0"
        controls = {
            "ind": 20.0, "men": 20.0, "men_1ind": 6.0,
            "men_5ind": 2.0, "men_fmp": 2.0, "men_pauv": 2.0,
            "ind_snv": 2000.0, **dict.fromkeys(DIRECT_WEIGHTS, 2.0),
            **dict.fromkeys(AGE_VARIABLES, 20.0 / len(AGE_VARIABLES)),
        }
        natural.append({"idcar_nat": zone, **controls})
        ff_natural.append({
            "natural_cell_id": zone, **dict.fromkeys(COVARIATES, 1.0),
        })
        for cell_index in range(2):
            cell_id = zone_index * 200000 + cell_index
            features = dict.fromkeys(COVARIATES, 1.0)
            features["owner_share"] = float(cell_index)
            base.append({
                "cell_id": cell_id, "natural_cell_id": zone,
                "natural_cell_size_m": 400,
                **{name: value / 2 for name, value in controls.items()},
            })
            ff_cell = {
                "cell_id": cell_id, "natural_cell_id": zone,
                "main_residences": 10.0, "dwellings": 10.0, **features,
                **dict.fromkeys(DIRECT_WEIGHTS.values(), 1.0),
            }
            base_ff.append(ff_cell)
            target_ff.append({
                **ff_cell,
                "natural_cell_id": (
                    "" if zone_index == 1 and cell_index == 1 else zone
                ),
                "main_residences": 15.0 if zone_index == 0 else 10.0,
                "social_housing_main_residences": 0.0 if zone_index == 0 else 1.0,
            })
            code = f"0100{zone_index + 1}"
            communes.append({
                "cell_id": cell_id, "idcom": code, "growth_unit": code,
                "main_residences": 10.0,
            })
            target_communes.append({
                **communes[-1],
                "main_residences": 15.0 if zone_index == 0 else 10.0,
            })
            reference.append({
                "idcar_200m": (
                    f"CRS3035RES200mN{zone_index * 400}E{cell_index * 200}"
                ),
                "idcar_nat": zone, "i_est_200": 0, "men": 10.0, "ind": 10.0,
                "men_1ind": 2.0 if cell_index == 0 else 4.0,
            })
    for filename, rows in (
        ("origins_2019_200m_composition.parquet", base),
        ("ff_cells_2021.parquet", base_ff),
        ("ff_cells_2022.parquet", target_ff),
        ("ff_natural_2021.parquet", ff_natural),
        ("ff_cell_communes_2021.parquet", communes),
        ("ff_cell_communes_2022.parquet", target_communes),
    ):
        pq.write_table(pa.Table.from_pylist(rows), output / filename)
    for vintage, year in ((2021, 2019), (2022, 2021)):
        (output / f"ff_cells_{vintage}.json").write_text(json.dumps({
            "grid_year": year, "signature": f"ff-{vintage}",
            "second_home_source": "hybrid_2024",
        }), encoding="utf-8")
    (output / "origins_2019_composition.json").write_text(json.dumps({
        "ff_signature": "ff-2021", "completed": True,
    }), encoding="utf-8")
    (output / "composition_method_choice_2021.json").write_text(json.dumps({
        "year": 2021, "chosen_methods": {"men_1ind": "within"},
    }), encoding="utf-8")

    def csv_text(rows: list[dict], delimiter: str = ",") -> str:
        buffer = StringIO(newline="")
        writer = csv.DictWriter(buffer, fieldnames=list(rows[0]), delimiter=delimiter)
        writer.writeheader()
        writer.writerows(rows)
        return buffer.getvalue()

    (tmp_path / "carreaux_nivNaturel_met.csv").write_text(
        csv_text(natural), encoding="utf-8", newline=""
    )
    (tmp_path / "carreaux_200m_met.csv").write_text(
        csv_text(reference), encoding="utf-8", newline=""
    )
    raw = yaml.safe_load(
        (Path("config") / "origins.yaml").read_text(encoding="utf-8")
    )
    columns = raw["filosofi"]["temporal_census_columns"]
    census = []
    for zone_index in range(2):
        row = {"CODGEO": f"0100{zone_index + 1}"}
        for measures in columns.values():
            row.update({column: 100 for column in measures.values()})
            row[measures["under_15"]] = 300
        if zone_index == 0:
            row[columns[2021]["individuals"]] = 133.1
            row[columns[2021]["households"]] = 172.8
        census.append(row)
    census_zip = tmp_path / "census.zip"
    with zipfile.ZipFile(census_zip, "w") as archive:
        archive.writestr("dossier_complet.csv", csv_text(census, ";"))
    raw["report"]["interim_directory"] = str(output)
    raw["report"]["output_directory"] = str(output)
    raw["jobs"]["log_directory"] = str(tmp_path / "logs")
    raw["filosofi"]["temporal_2019"]["natural_destination"] = str(tmp_path)
    raw["filosofi"]["temporal_2019"]["200m_destination"] = str(tmp_path)
    raw["census"][2021]["path"] = str(census_zip)
    raw["downscale"]["default_method"] = "proportional"
    config = tmp_path / "config.yaml"
    config.write_text(yaml.safe_dump(raw), encoding="utf-8")

    assert main([
        "--base", "2019", "--target", "2021", "--variant", variant,
        "--allocation", allocation,
        "--config", str(config),
    ]) == 0
    product = output / (
        f"origins_2021_from_2019_{variant}_{allocation}_200m.parquet"
    )
    rows = pq.read_table(product).to_pylist()
    expected_cells = (
        {0, 1, 100000, 100001, 200000, 200001, 300000, 300001}
        if allocation == "natural" else {0, 1, 200000}
    )
    assert {row["cell_id"] for row in rows} == expected_cells
    expected_ind = 42.0 if variant == "a" else 50.0
    expected_men = 44.0 if variant == "a" else 50.0
    assert sum(row["ind"] for row in rows) == pytest.approx(expected_ind)
    assert sum(row["men"] for row in rows) == pytest.approx(expected_men)
    assert sum(row["ind"] for row in rows if row["cell_id"] < 200000) == (
        pytest.approx(expected_ind - 20)
    )
    assert sum(row["men"] for row in rows if row["cell_id"] < 200000) == (
        pytest.approx(expected_men - 20)
    )
    for row in rows:
        assert sum(row[name] for name in AGE_VARIABLES) == pytest.approx(row["ind"])
    summary = json.loads(product.with_suffix(".json").read_text(encoding="utf-8"))
    assert summary["totals"]["ind"] == pytest.approx(expected_ind)
    assert summary["allocation"] == allocation
    if allocation == "commune":
        assert summary["fallbacks"]["target_ff_cells_outside_scope"] == 1
        assert summary["fallbacks"]["zero_weight_units_log_soc"] == 1
    else:
        assert summary["fallbacks"]["natural_cells"] == 2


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


def test_report_aligns_sparse_predictions_to_pilot_scope(tmp_path) -> None:
    from landgrid.origins.temporal import _scope_temporal_report_product

    def write(name, rows):
        path = tmp_path / name
        pq.write_table(pa.Table.from_pylist(rows), path)
        return path

    base_rows = [
        {"cell_id": 1, "natural_cell_id": "pilot", "natural_cell_size_m": 400,
         "ind": 8.0, "men": 4.0, "age": 3.0},
        {"cell_id": 2, "natural_cell_id": "pilot", "natural_cell_size_m": 400,
         "ind": 2.0, "men": 1.0, "age": 1.0},
    ]
    base = write("direct.parquet", base_rows)
    temporal = write("temporal.parquet", [
        {**base_rows[0], "ind": 7.0},
        {**base_rows[0], "cell_id": 3, "natural_cell_id": "outside",
         "ind": 2.0, "men": 1.0},
    ])
    ff = write("ff.parquet", [{"cell_id": 1}, {"cell_id": 3}])
    output = tmp_path / "scoped.parquet"
    with duckdb.connect() as connection:
        coverage = _scope_temporal_report_product(
            connection, base, temporal, ff, output
        )
    rows = pq.read_table(output).to_pylist()
    assert sorted((row["cell_id"], row["ind"]) for row in rows) == [
        (1, 7.0), (2, 0.0),
    ]
    assert next(row for row in rows if row["cell_id"] == 2)["age"] == 0.0
    assert coverage == {
        "zero_filled_cells": 1,
        "reassigned_cells": 0,
        "outside_cells": 1,
        "outside_natural_cells": 1,
        "outside_individuals": 2.0,
        "outside_households": 1.0,
    }


def test_report_rejects_missing_prediction_when_ff_cell_exists(tmp_path) -> None:
    from landgrid.origins.temporal import _scope_temporal_report_product

    base = tmp_path / "direct.parquet"
    temporal = tmp_path / "temporal.parquet"
    ff = tmp_path / "ff.parquet"
    rows = [
        {"cell_id": 1, "natural_cell_id": "pilot", "natural_cell_size_m": 400,
         "ind": 1.0, "men": 1.0},
        {"cell_id": 2, "natural_cell_id": "pilot", "natural_cell_size_m": 400,
         "ind": 1.0, "men": 1.0},
    ]
    pq.write_table(pa.Table.from_pylist(rows), base)
    pq.write_table(pa.Table.from_pylist(rows[:1]), temporal)
    pq.write_table(pa.Table.from_pylist([{"cell_id": 1}, {"cell_id": 2}]), ff)
    with duckdb.connect() as connection:
        with pytest.raises(ValueError, match="missing.*FF"):
            _scope_temporal_report_product(
                connection, base, temporal, ff, tmp_path / "scoped.parquet"
            )


def test_report_rejects_conflicting_natural_cell_assignments(tmp_path) -> None:
    from landgrid.origins.temporal import _scope_temporal_report_product

    row = {
        "cell_id": 1, "natural_cell_id": "pilot", "natural_cell_size_m": 400,
        "ind": 1.0, "men": 1.0,
    }
    direct, temporal, ff = (tmp_path / name for name in (
        "direct.parquet", "temporal.parquet", "ff.parquet"
    ))
    pq.write_table(pa.Table.from_pylist([row]), direct)
    pq.write_table(
        pa.Table.from_pylist([{**row, "natural_cell_id": "other"}]), temporal
    )
    pq.write_table(pa.Table.from_pylist([{"cell_id": 1}]), ff)
    with duckdb.connect() as connection:
        with pytest.raises(ValueError, match="natural-cell assignments differ"):
            _scope_temporal_report_product(
                connection, direct, temporal, ff, tmp_path / "scoped.parquet"
            )


def test_report_remaps_base_natural_cells_and_uses_complete_target_scope(
    tmp_path,
) -> None:
    from landgrid.origins.temporal import (
        _scope_temporal_report_product,
        _temporal_shared_report_scope,
    )

    def write(name, rows):
        path = tmp_path / name
        pq.write_table(pa.Table.from_pylist(rows), path)
        return path

    direct = write("direct.parquet", [
        {"cell_id": 1, "natural_cell_id": "target-a", "natural_cell_size_m": 400,
         "ind": 8.0, "men": 4.0},
        {"cell_id": 2, "natural_cell_id": "target-a", "natural_cell_size_m": 400,
         "ind": 2.0, "men": 1.0},
        {"cell_id": 3, "natural_cell_id": "target-b", "natural_cell_size_m": 400,
         "ind": 6.0, "men": 3.0},
        {"cell_id": 4, "natural_cell_id": "target-b", "natural_cell_size_m": 400,
         "ind": 4.0, "men": 2.0},
    ])
    temporal = write("temporal.parquet", [
        {"cell_id": 1, "natural_cell_id": "base-a", "natural_cell_size_m": 200,
         "ind": 9.0, "men": 4.5},
        {"cell_id": 2, "natural_cell_id": "base-b", "natural_cell_size_m": 400,
         "ind": 3.0, "men": 1.5},
        {"cell_id": 3, "natural_cell_id": "base-b", "natural_cell_size_m": 400,
         "ind": 7.0, "men": 3.5},
        {"cell_id": 5, "natural_cell_id": "base-b", "natural_cell_size_m": 400,
         "ind": 1.0, "men": 0.5},
    ])
    ff = write("ff.parquet", [{"cell_id": i} for i in range(1, 6)])
    shared = tmp_path / "shared.parquet"
    scoped = tmp_path / "scoped.parquet"
    with duckdb.connect() as connection:
        exclusions = _temporal_shared_report_scope(
            connection, direct, temporal, shared
        )
        coverage = _scope_temporal_report_product(
            connection, shared, temporal, ff, scoped,
            allow_natural_reassignment=True,
        )

    assert exclusions == {
        "natural_cells": 1, "cells": 2, "individuals": 10.0, "households": 5.0,
    }
    rows = sorted(pq.read_table(scoped).to_pylist(), key=lambda row: row["cell_id"])
    assert rows == [
        {"cell_id": 1, "natural_cell_id": "target-a", "natural_cell_size_m": 400,
         "ind": 9.0, "men": 4.5},
        {"cell_id": 2, "natural_cell_id": "target-a", "natural_cell_size_m": 400,
         "ind": 3.0, "men": 1.5},
    ]
    assert coverage["reassigned_cells"] == 2
    assert coverage["zero_filled_cells"] == 0
    assert coverage["outside_cells"] == 2
    assert coverage["outside_individuals"] == pytest.approx(8.0)


def test_report_command_compares_sparse_variants_on_pilot(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import landgrid.origins.report as report
    import landgrid.origins.temporal as temporal
    from landgrid.origins.fichiers_fonciers import load_origins_config

    output = tmp_path / "interim"
    output.mkdir()
    natural_id = "CRS3035RES1000mN2400000E4000000"
    incomplete_id = "CRS3035RES1000mN2400000E4001000"
    outside_id = "CRS3035RES1000mN2400000E4002000"
    first_cell = (2400000 // 200) * 100000 + (4000000 // 200)
    values = {
        "ind": 10.0, "men": 5.0, "ind_0_3": 1.0, "ind_4_5": 1.0,
        "ind_6_10": 1.0, "ind_11_17": 1.0, "ind_65_79": 1.0, "ind_80p": 1.0,
    }
    direct = [
        {"cell_id": first_cell + i, "natural_cell_id": natural_id,
         "natural_cell_size_m": 1000, **values}
        for i in range(2)
    ] + [
        {"cell_id": first_cell + i, "natural_cell_id": incomplete_id,
         "natural_cell_size_m": 1000, **values}
        for i in (5, 6)
    ]
    variant = [
        direct[0],
        *direct[2:],
        {**direct[0], "cell_id": first_cell + 10, "natural_cell_id": outside_id},
    ]
    ff = [
        {"cell_id": row["cell_id"], "main_residences": 1.0}
        for row in variant
    ]
    communes = [
        {"cell_id": row["cell_id"], "idcom": "33001",
         "main_residences": 1.0}
        for row in variant
    ]
    for name, rows in (
        ("origins_2021_200m_composition.parquet", direct),
        ("origins_2019_200m_composition.parquet", direct),
        ("ff_cells_2022.parquet", ff),
        ("ff_cell_communes_2021.parquet", communes),
        ("ff_cell_communes_2022.parquet", communes),
    ):
        pq.write_table(pa.Table.from_pylist(rows), output / name)
    distribution = {
        "median": 1.0, "deciles": {f"p{i}": 1.0 for i in range(10, 100, 10)},
        "below_0_5": 0, "above_2": 0,
    }
    for allocation in ("commune", "natural"):
        allocation_rows = variant if allocation == "commune" else [
            {**direct[0], "natural_cell_id": "CRS3035RES200mN2400000E4000000",
             "natural_cell_size_m": 200},
            {**direct[1], "natural_cell_id": "CRS3035RES200mN2400000E4000200",
             "natural_cell_size_m": 200, "ind": 0.0, "men": 0.0},
            direct[2],
            variant[-1],
        ]
        pq.write_table(
            pa.Table.from_pylist(allocation_rows),
            output / f"origins_2021_from_2019_a_{allocation}_200m.parquet",
        )
        (output / f"origins_2021_from_2019_a_{allocation}_200m.json").write_text(
            json.dumps({
                "age_margin_adjustment": {"cell_distribution": distribution},
                "unmatched_communes": {"base": 0, "target": 0},
                "fallbacks": {"department_growth_by_variable": {
                    "ind_0_3": {
                        "units": 1, "population_2021": 100.0,
                        "missing_population_units": 0,
                    },
                }},
            }),
            encoding="utf-8",
        )

    def csv_text(rows):
        stream = StringIO(newline="")
        writer = csv.DictWriter(stream, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)
        return stream.getvalue()

    reference = [
        {
            "idcar_200m": f"CRS3035RES200mN2400000E{4000000 + 200 * i}",
            "idcar_1km": natural_id, "idcar_nat": natural_id,
            "lcog_geo": "33001", "i_est_200": 0, **values,
        }
        for i in range(2)
    ] + [
        {
            "idcar_200m": f"CRS3035RES200mN2400000E{4000000 + 200 * i}",
            "idcar_1km": incomplete_id, "idcar_nat": incomplete_id,
            "lcog_geo": "33001", "i_est_200": 0, **values,
        }
        for i in (5, 6)
    ]
    natural = [
        {"idcar_nat": cell, "tmaille": 1000, **{
            name: value * 2 for name, value in values.items()
        }}
        for cell in (natural_id, incomplete_id)
    ]
    reference_zip = tmp_path / "reference.zip"
    natural_zip = tmp_path / "natural.zip"
    census_zip = tmp_path / "census.zip"
    for archive, member, content in (
        (reference_zip, "carreaux_200m_met.csv", csv_text(reference)),
        (natural_zip, "carreaux_nivNaturel_met.csv", csv_text(natural)),
        (census_zip, "dossier_complet.csv", "CODGEO;P21_PMEN\n33001;20\n"),
    ):
        with zipfile.ZipFile(archive, "w") as zipped:
            zipped.writestr(member, content)
    eurostat = tmp_path / "eurostat.parquet"
    pq.write_table(pa.Table.from_pylist([
        {"GRD_ID": natural_id, "T": 20.0, "LAND_SURFACE": 1.0},
    ]), eurostat)
    pilot = tmp_path / "pilot.yaml"
    pilot.write_text('department: "33"\n', encoding="utf-8")
    config = load_origins_config()
    config = replace(
        config,
        filosofi_200m_archive=str(reference_zip),
        filosofi_natural_archive=str(natural_zip),
        census={**config.census, 2021: replace(
            config.census[2021], path=str(census_zip)
        )},
        report=replace(
            config.report, output_directory=str(output),
            count_suppression_threshold=0,
        ),
        validation=replace(config.validation, eurostat_grid=str(eurostat)),
    )
    monkeypatch.setattr(temporal, "load_origins_config", lambda *args: config)

    def load_boundary(connection, *_args):
        connection.execute("LOAD spatial")
        connection.execute(
            "CREATE TEMP TABLE department_boundary AS SELECT "
            "ST_GeomFromText('POLYGON ((4000000 2400000,4001000 2400000,"
            "4001000 2401000,4000000 2401000,4000000 2400000))') AS geom"
        )

    monkeypatch.setattr(report, "_load_department_boundary", load_boundary)
    path = temporal.build_temporal_test_report(pilot_config_path=pilot)
    content = path.read_text(encoding="utf-8")
    assert "| natural | ind_0_3 | 1 | 100.0 |" in content
    assert (
        "Incomplete-coverage exclusions from the direct 2021 grid: 1 natural "
        "cells, 2 200 m cells, 20.0 individuals and 10.0 households."
        in content
    )
    assert "| commune | 1 | 0 | 3 | 2 | 30.0 | 15.0 |" in content
    assert "| natural | 0 | 2 | 2 | 2 | 20.0 | 10.0 |" in content
    assert (
        "| Variant a / natural | 1000 | individuals | 1 | 1 | 10.0 | 20.0 |"
        in content
    )
    assert (
        "| Variant a / commune | individuals | 1000 | <300 | 2 | 2 | 5.000 |"
        in content
    )
    reference.append({
        **reference[0],
        "idcar_200m": "CRS3035RES200mN2400000E4004000",
        "idcar_nat": "CRS3035RES1000mN2400000E4004000",
    })
    with zipfile.ZipFile(reference_zip, "w") as zipped:
        zipped.writestr("carreaux_200m_met.csv", csv_text(reference))
    with pytest.raises(ValueError, match="non-imputed INSEE cells"):
        temporal.build_temporal_test_report(pilot_config_path=pilot)


def test_temporal_2021_to_2023_uses_census_and_writes_comparison(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import landgrid.origins.temporal as temporal
    from landgrid.origins.composition import AGE_VARIABLES, COVARIATES, DIRECT_WEIGHTS

    output = tmp_path / "interim"
    output.mkdir()
    zone = "CRS3035RES400mN0E0"
    controls = {
        "ind": 20.0,
        "men": 20.0,
        "men_1ind": 6.0,
        "men_5ind": 2.0,
        "men_fmp": 2.0,
        "men_pauv": 2.0,
        "ind_snv": 2000.0,
        **dict.fromkeys(DIRECT_WEIGHTS, 2.0),
        **dict.fromkeys(AGE_VARIABLES, 20.0 / len(AGE_VARIABLES)),
    }
    base = [
        {
            "cell_id": cell_id,
            "natural_cell_id": zone,
            "natural_cell_size_m": 400,
            **{name: value / 2 for name, value in controls.items()},
        }
        for cell_id in (0, 1)
    ]
    ff_features = dict.fromkeys(COVARIATES, 1.0)
    base_ff = [
        {
            "cell_id": cell_id,
            "natural_cell_id": zone,
            "main_residences": 10.0,
            "dwellings": 10.0,
            **ff_features,
            **dict.fromkeys(DIRECT_WEIGHTS.values(), 1.0),
        }
        for cell_id in (0, 1)
    ]
    target_ff = [
        {
            **row,
            "main_residences": 15.0,
            "social_housing_main_residences": 0.0,
        }
        for row in base_ff
    ]
    base_communes = [
        {
            "cell_id": cell_id,
            "idcom": code,
            "growth_unit": "01001",
            "main_residences": 10.0,
        }
        for cell_id, code in zip((0, 1), ("01001", "01002"), strict=True)
    ]
    base_communes.append({
        "cell_id": 999, "idcom": "01001", "growth_unit": "01001",
        "main_residences": 20.0,
    })
    target_communes = [
        {
            "cell_id": cell_id,
            "idcom": "01003",
            "growth_unit": "01001",
            "main_residences": 15.0,
        }
        for cell_id in (0, 1)
    ]
    for filename, rows in (
        ("origins_2021_200m_composition.parquet", base),
        ("ff_cells_2022.parquet", base_ff),
        ("ff_cells_2024.parquet", target_ff),
        ("ff_natural_2022.parquet", [
            {"natural_cell_id": zone, **dict.fromkeys(COVARIATES, 1.0)}
        ]),
        ("ff_cell_communes_2022.parquet", base_communes),
        ("ff_cell_communes_2024.parquet", target_communes),
    ):
        pq.write_table(pa.Table.from_pylist(rows), output / filename)
    for vintage, year, second_home_source in (
        (2022, 2021, "hybrid_2024"),
        (2024, 2021, "own"),
    ):
        (output / f"ff_cells_{vintage}.json").write_text(json.dumps({
            "grid_year": year,
            "signature": f"ff-{vintage}",
            "second_home_source": second_home_source,
        }), encoding="utf-8")
    (output / "origins_2021_composition.json").write_text(json.dumps({
        "ff_signature": "ff-2022", "completed": True,
    }), encoding="utf-8")
    (output / "composition_method_choice_2021.json").write_text(json.dumps({
        "year": 2021, "chosen_methods": {},
    }), encoding="utf-8")

    def csv_text(rows: list[dict], delimiter: str = ",") -> str:
        buffer = StringIO(newline="")
        writer = csv.DictWriter(buffer, fieldnames=list(rows[0]), delimiter=delimiter)
        writer.writeheader()
        writer.writerows(rows)
        return buffer.getvalue()

    raw = yaml.safe_load(
        (Path("config") / "origins.yaml").read_text(encoding="utf-8")
    )
    base_columns = raw["filosofi"]["temporal_census_columns"][2021]
    source_rows = []
    for code in ("01001", "01002"):
        row = {"CODGEO": code}
        for measure, column in base_columns.items():
            row[column] = 50 if measure in {"individuals", "households"} else 10
        row[base_columns["under_15"]] = 30
        source_rows.append(row)
    census_2021 = tmp_path / "census_2021.zip"
    with zipfile.ZipFile(census_2021, "w") as archive:
        archive.writestr("dossier_complet.csv", csv_text(source_rows, ";"))

    temporal_measures = {
        "individuals": (
            "LOG_T4",
            "DS_RP_SERIE_HISTORIQUE",
            "DWELLINGS_POPSIZE_OCS_DW_MAIN",
        ),
        "households": (
            "LOG_T1", "DS_RP_SERIE_HISTORIQUE", "DWELLINGS_OCS_DW_MAIN"
        ),
        "under_15": ("POP_T1", "DS_RP_POPULATION_PRINC", "POP_AGE_Y_LT15"),
        "age_6_10": ("FOR_T1", "DS_RP_EDUCATION_PRINC", "POP_AGE_Y6T10"),
        "age_11_14": ("FOR_T1", "DS_RP_EDUCATION_PRINC", "POP_AGE_Y11T14"),
        "age_15_17": ("FOR_T1", "DS_RP_EDUCATION_PRINC", "POP_AGE_Y15T17"),
        "age_18_24": ("FOR_T1", "DS_RP_EDUCATION_PRINC", "POP_AGE_Y18T24"),
        "age_25_39": ("POP_T1", "DS_RP_POPULATION_PRINC", "POP_AGE_Y25T39"),
        "age_40_54": ("POP_T1", "DS_RP_POPULATION_PRINC", "POP_AGE_Y40T54"),
        "age_55_64": ("POP_T1", "DS_RP_POPULATION_PRINC", "POP_AGE_Y55T64"),
        "age_65_79": ("POP_T1", "DS_RP_POPULATION_PRINC", "POP_AGE_Y65T79"),
        "age_80p": ("POP_T1", "DS_RP_POPULATION_PRINC", "POP_AGE_Y_GE80"),
    }
    target_values = {
        "individuals": 150.0,
        "households": 130.0,
        "under_15": 45.0,
        "age_6_10": 15.0,
        "age_11_14": 15.0,
        "age_15_17": 15.0,
    }
    census_rows = []
    for measure, (table, dataset, selector) in temporal_measures.items():
        if measure == "age_65_79":
            continue
        census_rows.append({
            "GEO": "01003",
            "GEO_OBJECT": "COM",
            "TIME_PERIOD": "2023",
            "ID_TAB": table,
            "DS": dataset,
            "TAB_MEASURE": selector,
            "OBS_VALUE": target_values.get(measure, 10.0),
        })
    census_2023 = tmp_path / "census_2023.parquet"
    pq.write_table(pa.Table.from_pylist(census_rows), census_2023)

    natural = [{"idcar_nat": zone, "tmaille": 400, **controls}]
    reference = [
        {
            "idcar_200m": f"CRS3035RES200mN0E{cell_id * 200}",
            "idcar_nat": zone,
            "i_est_200": 0,
            **{name: value / 2 for name, value in controls.items()},
        }
        for cell_id in (0, 1)
    ]
    for archive_path, member, rows in (
        (tmp_path / "filosofi_natural.zip", "carreaux_nivNaturel_met.csv", natural),
        (tmp_path / "filosofi_200m.zip", "carreaux_200m_met.csv", reference),
    ):
        with zipfile.ZipFile(archive_path, "w") as archive:
            archive.writestr(member, csv_text(rows))

    raw["filosofi"]["natural_archive"] = str(tmp_path / "filosofi_natural.zip")
    raw["filosofi"]["200m_archive"] = str(tmp_path / "filosofi_200m.zip")
    raw["census"][2021]["path"] = str(census_2021)
    raw["census"][2023]["path"] = str(census_2023)
    raw["census"][2023]["temporal_measures"] = {
        name: {
            "table_id": table,
            "dataset_id": dataset,
            "measure": selector,
        }
        for name, (table, dataset, selector) in temporal_measures.items()
    }
    raw["cog"]["passage_path"] = str(tmp_path / "passage.zip")
    raw["report"]["interim_directory"] = str(output)
    raw["report"]["output_directory"] = str(output)
    raw["jobs"]["log_directory"] = str(tmp_path / "logs")
    raw["downscale"]["default_method"] = "proportional"
    config_path = tmp_path / "config.yaml"
    config_path.write_text(yaml.safe_dump(raw), encoding="utf-8")

    def passage_edges(_path, *, source_year, target_year):
        assert target_year == 2026
        return tuple(
            (code, "01001")
            for code in ("01001", "01002", "01003")
        )

    monkeypatch.setattr(temporal, "load_cog_passage_edges", passage_edges)

    assert temporal.main([
        "--base", "2021", "--target", "2023", "--config", str(config_path),
    ]) == 0
    product = output / "origins_2023_200m.parquet"
    summary = json.loads(product.with_suffix(".json").read_text(encoding="utf-8"))
    rows = pq.read_table(product).to_pylist()

    assert {row["cell_id"] for row in rows} == {0, 1, 100000, 100001}
    assert sum(row["ind"] for row in rows) == pytest.approx(30.0)
    assert sum(row["men"] for row in rows) == pytest.approx(26.0)
    assert summary["totals_by_variable"]["ind"] == {
        "base_2021": 20.0, "target_2023": 30.0, "change": 10.0,
    }
    assert summary["totals_by_variable"]["men"] == {
        "base_2021": 20.0, "target_2023": 26.0, "change": 6.0,
    }
    assert "P21_PMEN" in summary["growth_sources"]["ind"]["source"]
    assert (
        summary["growth_sources"]["men"]["fallback"] == "department, then individuals"
    )
    assert summary["growth_sources"]["ind_65_79"]["fallback_units"] == 1
    assert summary["fallbacks"]["growth_to_individual_ind_65_79"] == 1
    assert summary["fallbacks"]["incomplete_growth_units"] == 0
    assert summary["national"]["incomplete_growth_units"] == 0
    assert summary["fallbacks"]["natural_downscale_fallback_cells"] == {
        "dwellings": 0,
        "filosofi_households": 0,
    }
    assert summary["growth_sources"]["ind"]["census_growth"]["factor"] == 1.5
    assert summary["growth_sources"]["ind"]["census_growth"]["source_total"] == 50
    assert summary["growth_sources"]["ind"]["census_growth"]["target_total"] == 75
    assert summary["growth_sources"]["ind_0_3"]["department_fallback"] == {
        "units": 1, "population_2021": 100.0, "missing_population_units": 0,
    }
    assert (
        summary["growth_sources"]["ind"]["grid_growth"]["factor"] == 1.5
    )
    assert (
        "DWELLINGS_POPSIZE_OCS_DW_MAIN"
        in summary["growth_sources"]["ind"]["source"]
    )
    (output / "origins_2021_composition.json").write_text(json.dumps({
        "completed": True, "ff_signature": "stale",
    }), encoding="utf-8")
    with pytest.raises(
        ValueError, match="base composition FF signature does not match"
    ):
        temporal.build_temporal_origins(
            base_year=2021, target_year=2023, config_path=config_path
        )
