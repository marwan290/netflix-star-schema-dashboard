"""
Rebuild Movie analysis PBIP semantic model + report against ./powerbi_data star schema.
Run once after prepare_netflix_data.py. Safe to re-run.
"""

from __future__ import annotations

import json
import shutil
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SM = ROOT / "Movie analysis.SemanticModel"
SM_DEF = SM / "definition"
SM_TABLES = SM_DEF / "tables"
RPT = ROOT / "Movie analysis.Report"
RPT_DEF = RPT / "definition"
RPT_PAGES = RPT_DEF / "pages"
DATA_FOLDER = str(ROOT / "powerbi_data").replace("\\", "\\\\") + "\\\\"

SCHEMA_VISUAL = (
    "https://developer.microsoft.com/json-schemas/fabric/item/report/"
    "definition/visualContainer/2.7.0/schema.json"
)
SCHEMA_PAGE = (
    "https://developer.microsoft.com/json-schemas/fabric/item/report/"
    "definition/page/2.1.0/schema.json"
)

# Stable lineage tags
LT = {
    "fact_titles": "48541404-1b30-5eee-8397-457fd969d86f",
    "dim_date": "3ba7afbc-ef19-5215-80f0-f8ab6e9af93f",
    "dim_country": "dc42654a-d3fd-5b9b-a42d-c3f7a4dccc92",
    "bridge_title_country": "1b200614-7caa-5ee7-af01-4911a0be83e7",
    "dim_genre": "374d47a8-c25c-52a9-a8da-7d7834ea1dbc",
    "bridge_title_genre": "4464a931-bead-5768-be97-5c71d403b115",
    "dim_person": "44a1fa51-deb9-5d30-91d3-6606630c0122",
    "bridge_title_person": "aeab0048-8b9f-593a-a856-8942a1713da9",
    "_Measures": "55f38214-a10b-5115-89b7-8e6ccc9695bd",
    "DataFolder": "6af3882d-bf55-575b-90f0-61bfabeac023",
}


def lid(*parts: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_DNS, "netflix.col." + ".".join(parts)))


def rid(*parts: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_DNS, "netflix.rel." + ".".join(parts)))


def vid(*parts: str) -> str:
    """20-char visual name (PBIR style)."""
    return uuid.uuid5(uuid.NAMESPACE_DNS, "netflix.viz." + ".".join(parts)).hex[:20]


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # Normalize to LF only — TMDL parsers reject accidental CRCRLF from CRLF sources.
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    path.write_text(normalized, encoding="utf-8", newline="\n")


def write_json(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2) + "\n", encoding="utf-8", newline="\n")


# ---------------------------------------------------------------------------
# TMDL helpers
# ---------------------------------------------------------------------------
def csv_partition(table: str, csv_name: str, type_transforms: list[tuple[str, str]]) -> str:
    transforms = ", ".join(f'{{"{c}", {t}}}' for c, t in type_transforms)
    return f"""\tpartition '{table}' = m
\t\tmode: import
\t\tsource =
\t\t\t\tlet
\t\t\t\t    Source = Csv.Document(
\t\t\t\t        File.Contents(DataFolder & "{csv_name}"),
\t\t\t\t        [Delimiter = ",", Encoding = 65001, QuoteStyle = QuoteStyle.Csv]
\t\t\t\t    ),
\t\t\t\t    #"Promoted Headers" = Table.PromoteHeaders(Source, [PromoteAllScalars = true]),
\t\t\t\t    #"Changed Type" = Table.TransformColumnTypes(#"Promoted Headers", {{{transforms}}})
\t\t\t\tin
\t\t\t\t    #"Changed Type"
"""


def col_text(table: str, name: str, *, hidden: bool = False, summarize: str = "none") -> str:
    h = "\n\t\tisHidden" if hidden else ""
    return f"""\tcolumn '{name}'
\t\tdataType: string{h}
\t\tlineageTag: {lid(table, name)}
\t\tsummarizeBy: {summarize}
\t\tsourceColumn: {name}

\t\tannotation SummarizationSetBy = Automatic
"""


def col_int(table: str, name: str, *, hidden: bool = False, summarize: str = "none") -> str:
    h = "\n\t\tisHidden" if hidden else ""
    return f"""\tcolumn '{name}'
\t\tdataType: int64{h}
\t\tformatString: 0
\t\tlineageTag: {lid(table, name)}
\t\tsummarizeBy: {summarize}
\t\tsourceColumn: {name}

\t\tannotation SummarizationSetBy = Automatic
"""


def col_date(table: str, name: str, *, hidden: bool = False) -> str:
    h = "\n\t\tisHidden" if hidden else ""
    return f"""\tcolumn '{name}'
\t\tdataType: dateTime{h}
\t\tformatString: yyyy-mm-dd
\t\tlineageTag: {lid(table, name)}
\t\tsummarizeBy: none
\t\tsourceColumn: {name}

\t\tannotation SummarizationSetBy = Automatic

\t\tannotation UnderlyingDateTimeDataType = Date
"""


def measure_block(
    name: str,
    expression: str,
    *,
    format_string: str | None = None,
    display_folder: str | None = None,
    description: str | None = None,
) -> str:
    lines = [f"\tmeasure '{name}' = {expression}"]
    if description:
        lines.insert(0, f"\t/// {description}")
    if format_string:
        lines.append(f"\t\tformatString: {format_string}")
    lines.append(f"\t\tlineageTag: {lid('_Measures', name)}")
    if display_folder:
        lines.append(f"\t\tdisplayFolder: {display_folder}")
    lines.append("")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Semantic model
# ---------------------------------------------------------------------------
def build_semantic_model() -> None:
    SM_TABLES.mkdir(parents=True, exist_ok=True)

    # Remove obsolete tables / expressions
    for obsolete in [
        SM_TABLES / "netflix_titles.tmdl",
        SM_TABLES / "LocalDateTable_98fa6c1a-abe1-4e29-8f67-6d7323ab4ed1.tmdl",
        SM_TABLES / "DateTableTemplate_fb62427e-dc2d-4f85-915a-baa6afdb5156.tmdl",
    ]:
        if obsolete.exists():
            obsolete.unlink()
            print(f"Removed {obsolete.name}")

    # expressions.tmdl — DataFolder parameter
    write(
        SM_DEF / "expressions.tmdl",
        f"""expression DataFolder = "{DATA_FOLDER}" meta [IsParameterQuery=true, Type="Text", IsParameterQueryRequired=true]
\tlineageTag: {LT['DataFolder']}

\tannotation PBI_NavigationStepName = Navigation

\tannotation PBI_ResultType = Text

""",
    )

    # model.tmdl
    write(
        SM_DEF / "model.tmdl",
        """model Model
\tculture: en-US
\tdefaultPowerBIDataSourceVersion: powerBI_V3
\tsourceQueryCulture: en-US
\tvalueFilterBehavior: independent
\tdataAccessOptions
\t\tlegacyRedirects
\t\treturnErrorValuesAsNull

annotation __PBI_TimeIntelligenceEnabled = 0

annotation PBI_QueryOrder = ["DataFolder","fact_titles","dim_date","dim_country","bridge_title_country","dim_genre","bridge_title_genre","dim_person","bridge_title_person","_Measures"]

annotation PBI_ProTooling = ["DevMode"]

ref table fact_titles
ref table dim_date
ref table dim_country
ref table bridge_title_country
ref table dim_genre
ref table bridge_title_genre
ref table dim_person
ref table bridge_title_person
ref table _Measures

ref cultureInfo en-US

""",
    )

    # relationships.tmdl
    # from = many side, to = one side
    rels = [
        # fact → dim_date (many:1, single)
        (
            "fact_date",
            "fact_titles.date_added",
            "dim_date.date",
            "oneDirection",
            True,
        ),
        # bridges → dims (many:1, single)
        (
            "bridge_country_dim",
            "bridge_title_country.country_id",
            "dim_country.country_id",
            "oneDirection",
            False,
        ),
        (
            "bridge_genre_dim",
            "bridge_title_genre.genre_id",
            "dim_genre.genre_id",
            "oneDirection",
            False,
        ),
        (
            "bridge_person_dim",
            "bridge_title_person.person_id",
            "dim_person.person_id",
            "oneDirection",
            False,
        ),
        # bridges → fact (many:1, BOTH — required so dim filters reach fact via bridge)
        (
            "bridge_country_fact",
            "bridge_title_country.show_id",
            "fact_titles.show_id",
            "bothDirections",
            False,
        ),
        (
            "bridge_genre_fact",
            "bridge_title_genre.show_id",
            "fact_titles.show_id",
            "bothDirections",
            False,
        ),
        (
            "bridge_person_fact",
            "bridge_title_person.show_id",
            "fact_titles.show_id",
            "bothDirections",
            False,
        ),
    ]
    rel_lines = []
    for name, frm, to, cf, join_date in rels:
        block = [f"relationship {rid(name)}"]
        if join_date:
            block.append("\tjoinOnDateBehavior: datePartOnly")
        block.append(f"\tcrossFilteringBehavior: {cf}")
        block.append(f"\tfromColumn: {frm}")
        block.append(f"\ttoColumn: {to}")
        block.append("")
        rel_lines.append("\n".join(block))
    write(SM_DEF / "relationships.tmdl", "\n".join(rel_lines) + "\n")

    # ---- fact_titles ----
    fact_calc_runtime = """\tcolumn movie_runtime_bucket = ```
\t\t\tVAR v = fact_titles[duration_value]
\t\t\tRETURN
\t\t\t    IF (
\t\t\t        fact_titles[type] <> "Movie",
\t\t\t        BLANK (),
\t\t\t        SWITCH (
\t\t\t            TRUE (),
\t\t\t            ISBLANK ( v ), "Unknown",
\t\t\t            v < 60, "< 60 min",
\t\t\t            v < 90, "60-89 min",
\t\t\t            v < 120, "90-119 min",
\t\t\t            v < 150, "120-149 min",
\t\t\t            "150+ min"
\t\t\t        )
\t\t\t)
\t\t\t```
\t\tdataType: string
\t\tlineageTag: """ + lid("fact_titles", "movie_runtime_bucket") + """
\t\tsummarizeBy: none

\t\tannotation SummarizationSetBy = Automatic
"""
    fact_calc_seasons = """\tcolumn tv_seasons_bucket = ```
\t\t\tVAR v = fact_titles[duration_value]
\t\t\tRETURN
\t\t\t    IF (
\t\t\t        fact_titles[type] <> "TV Show",
\t\t\t        BLANK (),
\t\t\t        SWITCH (
\t\t\t            TRUE (),
\t\t\t            ISBLANK ( v ), "Unknown",
\t\t\t            v = 1, "1 Season",
\t\t\t            v <= 3, "2-3 Seasons",
\t\t\t            v <= 5, "4-5 Seasons",
\t\t\t            "6+ Seasons"
\t\t\t        )
\t\t\t)
\t\t\t```
\t\tdataType: string
\t\tlineageTag: """ + lid("fact_titles", "tv_seasons_bucket") + """
\t\tsummarizeBy: none

\t\tannotation SummarizationSetBy = Automatic
"""
    # Sort keys must NOT reference the display buckets (sortByColumn circular dependency).
    fact_calc_sort_runtime = """\tcolumn movie_runtime_bucket_sort = ```
\t\t\tVAR v = fact_titles[duration_value]
\t\t\tRETURN
\t\t\t    IF (
\t\t\t        fact_titles[type] <> "Movie",
\t\t\t        99,
\t\t\t        SWITCH (
\t\t\t            TRUE (),
\t\t\t            ISBLANK ( v ), 99,
\t\t\t            v < 60, 1,
\t\t\t            v < 90, 2,
\t\t\t            v < 120, 3,
\t\t\t            v < 150, 4,
\t\t\t            5
\t\t\t        )
\t\t\t)
\t\t\t```
\t\tdataType: int64
\t\tisHidden
\t\tformatString: 0
\t\tlineageTag: """ + lid("fact_titles", "movie_runtime_bucket_sort") + """
\t\tsummarizeBy: none

\t\tannotation SummarizationSetBy = Automatic
"""
    fact_calc_sort_seasons = """\tcolumn tv_seasons_bucket_sort = ```
\t\t\tVAR v = fact_titles[duration_value]
\t\t\tRETURN
\t\t\t    IF (
\t\t\t        fact_titles[type] <> "TV Show",
\t\t\t        99,
\t\t\t        SWITCH (
\t\t\t            TRUE (),
\t\t\t            ISBLANK ( v ), 99,
\t\t\t            v = 1, 1,
\t\t\t            v <= 3, 2,
\t\t\t            v <= 5, 3,
\t\t\t            4
\t\t\t        )
\t\t\t)
\t\t\t```
\t\tdataType: int64
\t\tisHidden
\t\tformatString: 0
\t\tlineageTag: """ + lid("fact_titles", "tv_seasons_bucket_sort") + """
\t\tsummarizeBy: none

\t\tannotation SummarizationSetBy = Automatic
"""

    # Fix sortByColumn on buckets - need to set after columns defined
    fact_runtime_with_sort = fact_calc_runtime.replace(
        "\tsummarizeBy: none\n\n\t\tannotation SummarizationSetBy = Automatic\n",
        "\tsummarizeBy: none\n\t\tsortByColumn: movie_runtime_bucket_sort\n\n\t\tannotation SummarizationSetBy = Automatic\n",
        1,
    )
    fact_seasons_with_sort = fact_calc_seasons.replace(
        "\tsummarizeBy: none\n\n\t\tannotation SummarizationSetBy = Automatic\n",
        "\tsummarizeBy: none\n\t\tsortByColumn: tv_seasons_bucket_sort\n\n\t\tannotation SummarizationSetBy = Automatic\n",
        1,
    )

    write(
        SM_TABLES / "fact_titles.tmdl",
        f"""table fact_titles
\tlineageTag: {LT['fact_titles']}

{col_text('fact_titles', 'show_id')}
{col_text('fact_titles', 'type')}
{col_text('fact_titles', 'title')}
{col_text('fact_titles', 'rating')}
{col_int('fact_titles', 'release_year')}
{col_date('fact_titles', 'date_added')}
{col_int('fact_titles', 'duration_value')}
{col_text('fact_titles', 'duration_unit')}
{col_int('fact_titles', 'years_to_add')}
{col_text('fact_titles', 'content_freshness')}
{col_text('fact_titles', 'description')}
{fact_runtime_with_sort}
{fact_seasons_with_sort}
{fact_calc_sort_runtime}
{fact_calc_sort_seasons}
{csv_partition('fact_titles', 'fact_titles.csv', [
    ('show_id', 'type text'),
    ('type', 'type text'),
    ('title', 'type text'),
    ('rating', 'type text'),
    ('release_year', 'Int64.Type'),
    ('date_added', 'type date'),
    ('duration_value', 'Int64.Type'),
    ('duration_unit', 'type text'),
    ('years_to_add', 'Int64.Type'),
    ('content_freshness', 'type text'),
    ('description', 'type text'),
])}
\tannotation PBI_ResultType = Table

""",
    )

    # ---- dim_date ----
    month_name_col = f"""\tcolumn month_name
\t\tdataType: string
\t\tlineageTag: {lid('dim_date', 'month_name')}
\t\tsummarizeBy: none
\t\tsourceColumn: month_name
\t\tsortByColumn: month_num

\t\tannotation SummarizationSetBy = Automatic
"""
    day_col = f"""\tcolumn day_of_week
\t\tdataType: string
\t\tlineageTag: {lid('dim_date', 'day_of_week')}
\t\tsummarizeBy: none
\t\tsourceColumn: day_of_week

\t\tannotation SummarizationSetBy = Automatic
"""
    write(
        SM_TABLES / "dim_date.tmdl",
        f"""table dim_date
\tdataCategory: Time
\tlineageTag: {LT['dim_date']}

{col_date('dim_date', 'date')}
{col_int('dim_date', 'year')}
{col_int('dim_date', 'quarter')}
{col_int('dim_date', 'month_num')}
{month_name_col}
{col_text('dim_date', 'year_month')}
{day_col}
{csv_partition('dim_date', 'dim_date.csv', [
    ('date', 'type date'),
    ('year', 'Int64.Type'),
    ('quarter', 'Int64.Type'),
    ('month_num', 'Int64.Type'),
    ('month_name', 'type text'),
    ('year_month', 'type text'),
    ('day_of_week', 'type text'),
])}
\tannotation PBI_ResultType = Table

""",
    )

    # ---- dim_country / bridge ----
    write(
        SM_TABLES / "dim_country.tmdl",
        f"""table dim_country
\tlineageTag: {LT['dim_country']}

{col_int('dim_country', 'country_id', hidden=True)}
{col_text('dim_country', 'country_name')}
{csv_partition('dim_country', 'dim_country.csv', [
    ('country_id', 'Int64.Type'),
    ('country_name', 'type text'),
])}
\tannotation PBI_ResultType = Table

""",
    )
    write(
        SM_TABLES / "bridge_title_country.tmdl",
        f"""table bridge_title_country
\tisHidden
\tlineageTag: {LT['bridge_title_country']}

{col_text('bridge_title_country', 'show_id', hidden=True)}
{col_int('bridge_title_country', 'country_id', hidden=True)}
{csv_partition('bridge_title_country', 'bridge_title_country.csv', [
    ('show_id', 'type text'),
    ('country_id', 'Int64.Type'),
])}
\tannotation PBI_ResultType = Table

""",
    )

    # ---- dim_genre / bridge ----
    write(
        SM_TABLES / "dim_genre.tmdl",
        f"""table dim_genre
\tlineageTag: {LT['dim_genre']}

{col_int('dim_genre', 'genre_id', hidden=True)}
{col_text('dim_genre', 'genre_name')}
{csv_partition('dim_genre', 'dim_genre.csv', [
    ('genre_id', 'Int64.Type'),
    ('genre_name', 'type text'),
])}
\tannotation PBI_ResultType = Table

""",
    )
    write(
        SM_TABLES / "bridge_title_genre.tmdl",
        f"""table bridge_title_genre
\tisHidden
\tlineageTag: {LT['bridge_title_genre']}

{col_text('bridge_title_genre', 'show_id', hidden=True)}
{col_int('bridge_title_genre', 'genre_id', hidden=True)}
{csv_partition('bridge_title_genre', 'bridge_title_genre.csv', [
    ('show_id', 'type text'),
    ('genre_id', 'Int64.Type'),
])}
\tannotation PBI_ResultType = Table

""",
    )

    # ---- dim_person / bridge (role kept visible) ----
    write(
        SM_TABLES / "dim_person.tmdl",
        f"""table dim_person
\tlineageTag: {LT['dim_person']}

{col_int('dim_person', 'person_id', hidden=True)}
{col_text('dim_person', 'person_name')}
{csv_partition('dim_person', 'dim_person.csv', [
    ('person_id', 'Int64.Type'),
    ('person_name', 'type text'),
])}
\tannotation PBI_ResultType = Table

""",
    )
    write(
        SM_TABLES / "bridge_title_person.tmdl",
        f"""table bridge_title_person
\tlineageTag: {LT['bridge_title_person']}

{col_text('bridge_title_person', 'show_id', hidden=True)}
{col_int('bridge_title_person', 'person_id', hidden=True)}
{col_text('bridge_title_person', 'role')}
{csv_partition('bridge_title_person', 'bridge_title_person.csv', [
    ('show_id', 'type text'),
    ('person_id', 'Int64.Type'),
    ('role', 'type text'),
])}
\tannotation PBI_ResultType = Table

""",
    )

    # ---- _Measures ----
    measures = []
    measures.append(
        measure_block(
            "Total Titles",
            "DISTINCTCOUNT ( fact_titles[show_id] )",
            format_string="#,##0",
            display_folder="01 Volume & Mix",
            description="Distinct titles - safe across multi-value genre/country bridges.",
        )
    )
    measures.append(
        measure_block(
            "Total Movies",
            """```
\t\t\tCALCULATE (
\t\t\t    [Total Titles],
\t\t\t    fact_titles[type] = "Movie"
\t\t\t)
\t\t\t```""",
            format_string="#,##0",
            display_folder="01 Volume & Mix",
        )
    )
    measures.append(
        measure_block(
            "Total TV Shows",
            """```
\t\t\tCALCULATE (
\t\t\t    [Total Titles],
\t\t\t    fact_titles[type] = "TV Show"
\t\t\t)
\t\t\t```""",
            format_string="#,##0",
            display_folder="01 Volume & Mix",
        )
    )
    measures.append(
        measure_block(
            "Movie Share %",
            "DIVIDE ( [Total Movies], [Total Titles] )",
            format_string="0.0%",
            display_folder="01 Volume & Mix",
        )
    )
    measures.append(
        measure_block(
            "TV Show Share %",
            "DIVIDE ( [Total TV Shows], [Total Titles] )",
            format_string="0.0%",
            display_folder="01 Volume & Mix",
        )
    )
    measures.append(
        measure_block(
            "Titles Added YTD",
            """```
\t\t\tCALCULATE (
\t\t\t    [Total Titles],
\t\t\t    DATESYTD ( dim_date[date] )
\t\t\t)
\t\t\t```""",
            format_string="#,##0",
            display_folder="02 Trends & Time Intelligence",
        )
    )
    measures.append(
        measure_block(
            "Titles Added PY",
            """```
\t\t\tCALCULATE (
\t\t\t    [Total Titles],
\t\t\t    SAMEPERIODLASTYEAR ( dim_date[date] )
\t\t\t)
\t\t\t```""",
            format_string="#,##0",
            display_folder="02 Trends & Time Intelligence",
        )
    )
    measures.append(
        measure_block(
            "YoY Growth %",
            """```
\t\t\tVAR CurrentPeriod = [Total Titles]
\t\t\tVAR PriorPeriod = [Titles Added PY]
\t\t\tRETURN
\t\t\t    DIVIDE ( CurrentPeriod - PriorPeriod, PriorPeriod )
\t\t\t```""",
            format_string="0.0%",
            display_folder="02 Trends & Time Intelligence",
            description="Safe DIVIDE handles blank/zero prior-year periods.",
        )
    )
    measures.append(
        measure_block(
            "Avg Movie Duration (Min)",
            """```
\t\t\tCALCULATE (
\t\t\t    AVERAGE ( fact_titles[duration_value] ),
\t\t\t    fact_titles[type] = "Movie",
\t\t\t    fact_titles[duration_unit] = "Minutes"
\t\t\t)
\t\t\t```""",
            format_string="#,##0.0",
            display_folder="03 Duration & Freshness",
        )
    )
    measures.append(
        measure_block(
            "Avg TV Show Seasons",
            """```
\t\t\tCALCULATE (
\t\t\t    AVERAGE ( fact_titles[duration_value] ),
\t\t\t    fact_titles[type] = "TV Show",
\t\t\t    fact_titles[duration_unit] = "Seasons"
\t\t\t)
\t\t\t```""",
            format_string="#,##0.00",
            display_folder="03 Duration & Freshness",
        )
    )
    measures.append(
        measure_block(
            "New Release Share %",
            """```
\t\t\tDIVIDE (
\t\t\t    CALCULATE (
\t\t\t        [Total Titles],
\t\t\t        fact_titles[content_freshness] = "New Release"
\t\t\t    ),
\t\t\t    [Total Titles]
\t\t\t)
\t\t\t```""",
            format_string="0.0%",
            display_folder="03 Duration & Freshness",
        )
    )
    measures.append(
        measure_block(
            "Avg Years to Add",
            "AVERAGE ( fact_titles[years_to_add] )",
            format_string="0.00",
            display_folder="03 Duration & Freshness",
        )
    )
    measures.append(
        measure_block(
            "Top Country Rank",
            """```
\t\t\tIF (
\t\t\t    ISINSCOPE ( dim_country[country_name] ),
\t\t\t    RANKX (
\t\t\t        ALLSELECTED ( dim_country[country_name] ),
\t\t\t        [Total Titles],
\t\t\t        ,
\t\t\t        DESC,
\t\t\t        DENSE
\t\t\t    )
\t\t\t)
\t\t\t```""",
            format_string="0",
            display_folder="04 Rankings",
        )
    )
    measures.append(
        measure_block(
            "Top Genre Rank",
            """```
\t\t\tIF (
\t\t\t    ISINSCOPE ( dim_genre[genre_name] ),
\t\t\t    RANKX (
\t\t\t        ALLSELECTED ( dim_genre[genre_name] ),
\t\t\t        [Total Titles],
\t\t\t        ,
\t\t\t        DESC,
\t\t\t        DENSE
\t\t\t    )
\t\t\t)
\t\t\t```""",
            format_string="0",
            display_folder="04 Rankings",
        )
    )

    write(
        SM_TABLES / "_Measures.tmdl",
        f"""table _Measures
\tlineageTag: {LT['_Measures']}

{''.join(measures)}
\tcolumn Ignore
\t\tdataType: int64
\t\tisHidden
\t\tformatString: 0
\t\tlineageTag: {lid('_Measures', 'Ignore')}
\t\tsummarizeBy: none
\t\tisNameInferred
\t\tsourceColumn: [Ignore]

\t\tannotation SummarizationSetBy = Automatic

\tpartition _Measures = calculated
\t\tmode: import
\t\tsource = ROW ( "Ignore", 1 )

\tannotation PBI_ResultType = Table

""",
    )

    # culture stays minimal
    write(SM_DEF / "cultures" / "en-US.tmdl", "cultureInfo en-US\n\n")
    print("Semantic model rebuilt.")


# ---------------------------------------------------------------------------
# Report helpers
# ---------------------------------------------------------------------------
DARK_BG = "#0B0F14"
CARD_BG = "#151B23"
ACCENT = "#E50914"
TEXT = "#F5F5F1"
MUTED = "#9AA4B2"


def lit_str(v: str) -> dict:
    return {"expr": {"Literal": {"Value": f"'{v}'"}}}


def lit_bool(v: bool) -> dict:
    return {"expr": {"Literal": {"Value": "true" if v else "false"}}}


def lit_d(v: float | int) -> dict:
    return {"expr": {"Literal": {"Value": f"{v}D"}}}


def solid(color: str) -> dict:
    return {"solid": {"color": lit_str(color)}}


def container_style(title: str | None = None, *, show_title: bool = True) -> dict:
    objs: dict = {
        "background": [
            {
                "properties": {
                    "show": lit_bool(True),
                    "color": solid(CARD_BG),
                    "transparency": lit_d(0),
                }
            }
        ],
        "border": [
            {
                "properties": {
                    "show": lit_bool(True),
                    "color": solid("#243041"),
                    "width": lit_d(1),
                    "radius": lit_d(6),
                }
            }
        ],
        "visualHeader": [{"properties": {"show": lit_bool(False)}}],
        "padding": [
            {
                "properties": {
                    "top": lit_d(8),
                    "bottom": lit_d(8),
                    "left": lit_d(8),
                    "right": lit_d(8),
                }
            }
        ],
    }
    if show_title and title:
        objs["title"] = [
            {
                "properties": {
                    "show": lit_bool(True),
                    "text": lit_str(title),
                    "fontColor": solid(TEXT),
                    "fontSize": lit_d(12),
                    "fontFamily": lit_str("Segoe UI Semibold"),
                    "alignment": lit_str("left"),
                }
            }
        ]
    else:
        objs["title"] = [{"properties": {"show": lit_bool(False)}}]
    return objs


def proj_measure(entity: str, prop: str, native: str | None = None) -> dict:
    return {
        "field": {
            "Measure": {
                "Expression": {"SourceRef": {"Entity": entity}},
                "Property": prop,
            }
        },
        "queryRef": f"{entity}.{prop}",
        "nativeQueryRef": native or prop,
    }


def proj_column(entity: str, prop: str, native: str | None = None, active: bool = True) -> dict:
    p = {
        "field": {
            "Column": {
                "Expression": {"SourceRef": {"Entity": entity}},
                "Property": prop,
            }
        },
        "queryRef": f"{entity}.{prop}",
        "nativeQueryRef": native or prop,
    }
    if active:
        p["active"] = True
    return p


def visual_card(name: str, x, y, w, h, z, measure: str, subtitle: str) -> dict:
    return {
        "$schema": SCHEMA_VISUAL,
        "name": name,
        "position": {"x": x, "y": y, "z": z, "width": w, "height": h, "tabOrder": z},
        "visual": {
            "visualType": "card",
            "query": {
                "queryState": {
                    "Values": {"projections": [proj_measure("_Measures", measure)]}
                }
            },
            "objects": {
                "labels": [
                    {
                        "properties": {
                            "color": solid(TEXT),
                            "fontSize": lit_d(28),
                            "fontFamily": lit_str("Segoe UI Semibold"),
                        }
                    }
                ],
                "categoryLabels": [
                    {
                        "properties": {
                            "show": lit_bool(True),
                            "color": solid(MUTED),
                            "fontSize": lit_d(10),
                            "fontFamily": lit_str("Segoe UI"),
                        }
                    }
                ],
            },
            "visualContainerObjects": container_style(subtitle),
            "drillFilterOtherVisuals": True,
        },
    }


def visual_textbox(name: str, x, y, w, h, z, text: str, *, size: float = 22, bold: bool = True) -> dict:
    run = {"value": text, "textStyle": {"fontSize": str(size), "color": TEXT}}
    if bold:
        run["textStyle"]["fontWeight"] = "bold"
    return {
        "$schema": SCHEMA_VISUAL,
        "name": name,
        "position": {"x": x, "y": y, "z": z, "width": w, "height": h, "tabOrder": z},
        "visual": {
            "visualType": "textbox",
            "objects": {
                "general": [{"properties": {"paragraphs": [{"textRuns": [run]}]}}]
            },
            "visualContainerObjects": {
                "background": [
                    {
                        "properties": {
                            "show": lit_bool(True),
                            "color": solid(DARK_BG),
                            "transparency": lit_d(100),
                        }
                    }
                ],
                "title": [{"properties": {"show": lit_bool(False)}}],
                "visualHeader": [{"properties": {"show": lit_bool(False)}}],
                "border": [{"properties": {"show": lit_bool(False)}}],
            },
            "drillFilterOtherVisuals": True,
        },
    }


def visual_slicer(
    name: str, x, y, w, h, z, entity: str, prop: str, title: str, mode: str = "Dropdown"
) -> dict:
    return {
        "$schema": SCHEMA_VISUAL,
        "name": name,
        "position": {"x": x, "y": y, "z": z, "width": w, "height": h, "tabOrder": z},
        "visual": {
            "visualType": "slicer",
            "query": {
                "queryState": {
                    "Values": {"projections": [proj_column(entity, prop)]}
                }
            },
            "objects": {
                "data": [{"properties": {"mode": lit_str(mode)}}],
                "selection": [
                    {
                        "properties": {
                            "selectAllCheckboxEnabled": lit_bool(True),
                            "singleSelect": lit_bool(False),
                        }
                    }
                ],
                "header": [
                    {
                        "properties": {
                            "show": lit_bool(True),
                            "text": lit_str(title),
                            "fontColor": solid(MUTED),
                            "fontSize": lit_d(10),
                        }
                    }
                ],
                "items": [
                    {
                        "properties": {
                            "fontColor": solid(TEXT),
                            "background": solid(CARD_BG),
                        }
                    }
                ],
            },
            "visualContainerObjects": container_style(None, show_title=False),
            "drillFilterOtherVisuals": True,
        },
    }


def topn_filter(entity: str, column: str, measure_entity: str, measure: str, n: int = 10) -> dict:
    """PBIR TopN uses From/Where with Expression + ItemCount + OrderBy (not Arg[])."""
    src = "d"
    ord_alias = "m"
    return {
        "name": vid("topn", entity, column),
        "field": {
            "Column": {
                "Expression": {"SourceRef": {"Entity": entity}},
                "Property": column,
            }
        },
        "type": "TopN",
        "filter": {
            "Version": 2,
            "From": [
                {"Name": src, "Entity": entity, "Type": 0},
                {"Name": ord_alias, "Entity": measure_entity, "Type": 0},
            ],
            "Where": [
                {
                    "Condition": {
                        "TopN": {
                            "Expression": {
                                "Column": {
                                    "Expression": {"SourceRef": {"Source": src}},
                                    "Property": column,
                                }
                            },
                            "ItemCount": n,
                            "OrderBy": [
                                {
                                    "Direction": 2,
                                    "Expression": {
                                        "Measure": {
                                            "Expression": {
                                                "SourceRef": {"Source": ord_alias}
                                            },
                                            "Property": measure,
                                        }
                                    },
                                }
                            ],
                        }
                    }
                }
            ],
        },
    }


def visual_bar(
    name: str,
    x,
    y,
    w,
    h,
    z,
    cat_entity: str,
    cat_prop: str,
    title: str,
    *,
    series_entity: str | None = None,
    series_prop: str | None = None,
    top_n: int | None = 10,
) -> dict:
    qs: dict = {
        "Category": {"projections": [proj_column(cat_entity, cat_prop)]},
        "Y": {"projections": [proj_measure("_Measures", "Total Titles")]},
    }
    if series_entity and series_prop:
        qs["Series"] = {"projections": [proj_column(series_entity, series_prop)]}
    vis = {
        "$schema": SCHEMA_VISUAL,
        "name": name,
        "position": {"x": x, "y": y, "z": z, "width": w, "height": h, "tabOrder": z},
        "visual": {
            "visualType": "barChart" if not series_entity else "clusteredBarChart",
            "query": {
                "queryState": qs,
                "sortDefinition": {
                    "sort": [
                        {
                            "field": {
                                "Measure": {
                                    "Expression": {"SourceRef": {"Entity": "_Measures"}},
                                    "Property": "Total Titles",
                                }
                            },
                            "direction": "Descending",
                        }
                    ],
                    "isDefaultSort": True,
                },
            },
            "objects": {
                "labels": [{"properties": {"show": lit_bool(False)}}],
                "legend": [
                    {
                        "properties": {
                            "show": lit_bool(bool(series_entity)),
                            "position": lit_str("TopCenter"),
                            "labelColor": solid(MUTED),
                        }
                    }
                ],
                "categoryAxis": [
                    {"properties": {"showAxisTitle": lit_bool(False), "labelColor": solid(MUTED)}}
                ],
                "valueAxis": [
                    {"properties": {"showAxisTitle": lit_bool(False), "labelColor": solid(MUTED)}}
                ],
                **(
                    {"dataPoint": [{"properties": {"fill": solid(ACCENT)}}]}
                    if not series_entity
                    else {}
                ),
            },
            "visualContainerObjects": container_style(title),
            "drillFilterOtherVisuals": True,
        },
    }
    # Intentionally no TopN filterConfig: some Desktop PBIR validators reject
    # programmatic TopN Condition shapes. Charts are sorted DESC by [Total Titles];
    # apply Filters > Top N = 10 in Desktop if you want a hard cap.
    _ = top_n
    return vis


def visual_line(
    name: str, x, y, w, h, z, title: str, *, with_type_series: bool = True
) -> dict:
    qs: dict = {
        "Category": {"projections": [proj_column("dim_date", "year")]},
        "Y": {"projections": [proj_measure("_Measures", "Total Titles")]},
    }
    if with_type_series:
        qs["Series"] = {"projections": [proj_column("fact_titles", "type")]}
    return {
        "$schema": SCHEMA_VISUAL,
        "name": name,
        "position": {"x": x, "y": y, "z": z, "width": w, "height": h, "tabOrder": z},
        "visual": {
            "visualType": "lineChart",
            "query": {
                "queryState": qs,
                "sortDefinition": {
                    "sort": [
                        {
                            "field": {
                                "Column": {
                                    "Expression": {"SourceRef": {"Entity": "dim_date"}},
                                    "Property": "year",
                                }
                            },
                            "direction": "Ascending",
                        }
                    ],
                    "isDefaultSort": True,
                },
            },
            "objects": {
                "legend": [
                    {
                        "properties": {
                            "show": lit_bool(True),
                            "position": lit_str("TopCenter"),
                            "labelColor": solid(MUTED),
                        }
                    }
                ],
                "categoryAxis": [
                    {"properties": {"showAxisTitle": lit_bool(False), "labelColor": solid(MUTED)}}
                ],
                "valueAxis": [
                    {"properties": {"showAxisTitle": lit_bool(False), "labelColor": solid(MUTED)}}
                ],
            },
            "visualContainerObjects": container_style(title),
            "drillFilterOtherVisuals": True,
        },
    }


def visual_donut(
    name: str, x, y, w, h, z, entity: str, prop: str, title: str
) -> dict:
    return {
        "$schema": SCHEMA_VISUAL,
        "name": name,
        "position": {"x": x, "y": y, "z": z, "width": w, "height": h, "tabOrder": z},
        "visual": {
            "visualType": "donutChart",
            "query": {
                "queryState": {
                    "Category": {"projections": [proj_column(entity, prop)]},
                    "Y": {"projections": [proj_measure("_Measures", "Total Titles")]},
                }
            },
            "objects": {
                "legend": [
                    {
                        "properties": {
                            "show": lit_bool(True),
                            "position": lit_str("Right"),
                            "labelColor": solid(MUTED),
                        }
                    }
                ],
                "labels": [{"properties": {"show": lit_bool(False)}}],
            },
            "visualContainerObjects": container_style(title),
            "drillFilterOtherVisuals": True,
        },
    }


def visual_column(
    name: str, x, y, w, h, z, cat_entity: str, cat_prop: str, title: str
) -> dict:
    return {
        "$schema": SCHEMA_VISUAL,
        "name": name,
        "position": {"x": x, "y": y, "z": z, "width": w, "height": h, "tabOrder": z},
        "visual": {
            "visualType": "columnChart",
            "query": {
                "queryState": {
                    "Category": {"projections": [proj_column(cat_entity, cat_prop)]},
                    "Y": {"projections": [proj_measure("_Measures", "Total Titles")]},
                },
                "sortDefinition": {
                    "sort": [
                        {
                            "field": {
                                "Column": {
                                    "Expression": {"SourceRef": {"Entity": cat_entity}},
                                    "Property": cat_prop,
                                }
                            },
                            "direction": "Ascending",
                        }
                    ],
                    "isDefaultSort": True,
                },
            },
            "objects": {
                "dataPoint": [{"properties": {"fill": solid(ACCENT)}}],
                "categoryAxis": [
                    {"properties": {"showAxisTitle": lit_bool(False), "labelColor": solid(MUTED)}}
                ],
                "valueAxis": [
                    {"properties": {"showAxisTitle": lit_bool(False), "labelColor": solid(MUTED)}}
                ],
                "labels": [{"properties": {"show": lit_bool(False)}}],
            },
            "visualContainerObjects": container_style(title),
            "drillFilterOtherVisuals": True,
        },
    }


def visual_matrix(
    name: str,
    x,
    y,
    w,
    h,
    z,
    row_entity: str,
    row_prop: str,
    col_entity: str,
    col_prop: str,
    title: str,
    top_n_rows: int | None = 10,
) -> dict:
    vis = {
        "$schema": SCHEMA_VISUAL,
        "name": name,
        "position": {"x": x, "y": y, "z": z, "width": w, "height": h, "tabOrder": z},
        "visual": {
            "visualType": "pivotTable",
            "query": {
                "queryState": {
                    "Rows": {"projections": [proj_column(row_entity, row_prop)]},
                    "Columns": {"projections": [proj_column(col_entity, col_prop)]},
                    "Values": {"projections": [proj_measure("_Measures", "Total Titles")]},
                }
            },
            "visualContainerObjects": container_style(title),
            "drillFilterOtherVisuals": True,
        },
    }
    _ = top_n_rows
    return vis


def visual_table(name: str, x, y, w, h, z, title: str) -> dict:
    cols = [
        ("fact_titles", "title"),
        ("fact_titles", "type"),
        ("fact_titles", "release_year"),
        ("fact_titles", "date_added"),
        ("fact_titles", "rating"),
        ("fact_titles", "duration_value"),
        ("fact_titles", "duration_unit"),
        ("fact_titles", "content_freshness"),
        ("fact_titles", "years_to_add"),
        ("fact_titles", "description"),
    ]
    return {
        "$schema": SCHEMA_VISUAL,
        "name": name,
        "position": {"x": x, "y": y, "z": z, "width": w, "height": h, "tabOrder": z},
        "visual": {
            "visualType": "tableEx",
            "query": {
                "queryState": {
                    "Values": {
                        "projections": [proj_column(e, p, active=False) for e, p in cols]
                    }
                }
            },
            "objects": {
                "columnHeaders": [
                    {
                        "properties": {
                            "fontColor": solid(TEXT),
                            "backColor": solid("#1C2430"),
                            "fontSize": lit_d(10),
                        }
                    }
                ],
                "values": [
                    {
                        "properties": {
                            "fontColor": solid(TEXT),
                            "backColor": solid(CARD_BG),
                            "fontSize": lit_d(9),
                        }
                    }
                ],
            },
            "visualContainerObjects": container_style(title),
            "drillFilterOtherVisuals": True,
        },
    }


def page_shell(name: str, display_name: str) -> dict:
    return {
        "$schema": SCHEMA_PAGE,
        "name": name,
        "displayName": display_name,
        "displayOption": "FitToPage",
        "height": 1080,
        "width": 1920,
        "objects": {
            "background": [
                {
                    "properties": {
                        "color": solid(DARK_BG),
                        "transparency": lit_d(0),
                    }
                }
            ],
            "outspacePane": [
                {
                    "properties": {
                        "width": lit_d(0),
                    }
                }
            ],
        },
    }


def build_report() -> None:
    # Clear old pages
    if RPT_PAGES.exists():
        shutil.rmtree(RPT_PAGES)
    RPT_PAGES.mkdir(parents=True, exist_ok=True)

    # Custom theme
    theme = {
        "name": "NetflixExecutiveDark",
        "dataColors": [
            "#E50914",
            "#46D369",
            "#F5C518",
            "#54B9C5",
            "#B0B0B0",
            "#E87B35",
            "#7B68EE",
            "#F5F5F1",
        ],
        "background": "#0B0F14",
        "foreground": "#F5F5F1",
        "tableAccent": "#E50914",
        "good": "#46D369",
        "neutral": "#F5C518",
        "bad": "#E50914",
        "maximum": "#E50914",
        "center": "#F5C518",
        "minimum": "#54B9C5",
        "textClasses": {
            "callout": {"fontFace": "Segoe UI Semibold", "fontSize": 28, "color": "#F5F5F1"},
            "title": {"fontFace": "Segoe UI Semibold", "fontSize": 12, "color": "#F5F5F1"},
            "header": {"fontFace": "Segoe UI Semibold", "fontSize": 11, "color": "#F5F5F1"},
            "label": {"fontFace": "Segoe UI", "fontSize": 10, "color": "#9AA4B2"},
        },
        "visualStyles": {
            "*": {
                "*": {
                    "background": [{"color": {"solid": {"color": "#151B23"}}}],
                    "border": [
                        {
                            "show": True,
                            "color": {"solid": {"color": "#243041"}},
                            "radius": 6,
                        }
                    ],
                    "visualHeader": [{"show": False}],
                }
            },
            "page": {
                "*": {
                    "background": [
                        {"color": {"solid": {"color": "#0B0F14"}}, "transparency": 0}
                    ]
                }
            },
        },
    }
    theme_dir = RPT / "StaticResources" / "RegisteredResources"
    theme_dir.mkdir(parents=True, exist_ok=True)
    write_json(theme_dir / "NetflixExecutiveDark.json", theme)

    # report.json
    write_json(
        RPT_DEF / "report.json",
        {
            "$schema": "https://developer.microsoft.com/json-schemas/fabric/item/report/definition/report/3.3.0/schema.json",
            "themeCollection": {
                "baseTheme": {
                    "name": "Fluent2-CY26SU10",
                    "reportVersionAtImport": {
                        "visual": "2.14.0",
                        "report": "3.4.0",
                        "page": "2.3.1",
                    },
                    "type": "SharedResources",
                },
                "customTheme": {
                    "name": "NetflixExecutiveDark",
                    "reportVersionAtImport": {
                        "visual": "2.14.0",
                        "report": "3.4.0",
                        "page": "2.3.1",
                    },
                    "type": "RegisteredResources",
                },
            },
            "objects": {
                "section": [
                    {
                        "properties": {
                            "verticalAlignment": {
                                "expr": {"Literal": {"Value": "'Top'"}}
                            }
                        }
                    }
                ]
            },
            "resourcePackages": [
                {
                    "name": "SharedResources",
                    "type": "SharedResources",
                    "items": [
                        {
                            "name": "Fluent2-CY26SU10",
                            "path": "BaseThemes/Fluent2-CY26SU10.json",
                            "type": "BaseTheme",
                        }
                    ],
                },
                {
                    "name": "RegisteredResources",
                    "type": "RegisteredResources",
                    "items": [
                        {
                            "name": "NetflixExecutiveDark",
                            "path": "NetflixExecutiveDark.json",
                            "type": "CustomTheme",
                        }
                    ],
                },
            ],
            "settings": {
                "useStylableVisualContainerHeader": True,
                "exportDataMode": "AllowSummarized",
                "defaultDrillFilterOtherVisuals": True,
                "allowChangeFilterTypes": True,
                "useEnhancedTooltips": True,
                "useDefaultAggregateDisplayName": True,
            },
        },
    )

    # -------- Page 1: Executive Overview --------
    p1 = "exec_overview"
    p1_dir = RPT_PAGES / p1 / "visuals"
    write_json(RPT_PAGES / p1 / "page.json", page_shell(p1, "Executive Overview"))

    visuals_p1 = []
    visuals_p1.append(
        visual_textbox(
            vid("p1", "title"),
            24,
            12,
            700,
            40,
            0,
            "Netflix Catalog — Executive Overview",
            size=22,
        )
    )
    visuals_p1.append(
        visual_textbox(
            vid("p1", "subtitle"),
            24,
            48,
            900,
            28,
            1,
            "Star-schema KPIs · distinct title counts · platform add-date trends",
            size=11,
            bold=False,
        )
    )

    # KPI row
    kpis = [
        ("Total Titles", "Total Titles"),
        ("Total Movies", "Movies"),
        ("Movie Share %", "Movie Share"),
        ("Total TV Shows", "TV Shows"),
        ("TV Show Share %", "TV Share"),
        ("Avg Movie Duration (Min)", "Avg Movie Min"),
        ("Avg TV Show Seasons", "Avg TV Seasons"),
        ("YoY Growth %", "YoY Growth"),
    ]
    kpi_w, kpi_h, gap, start_x, start_y = 220, 100, 12, 24, 84
    for i, (m, label) in enumerate(kpis):
        x = start_x + i * (kpi_w + gap)
        # Fit 8 cards: slightly narrower
        w = 220
        if i >= 6:
            pass
        visuals_p1.append(
            visual_card(vid("p1", "kpi", m), x, start_y, w, kpi_h, 10 + i, m, label)
        )

    # Recalculate to fit 1920: 8*220 + 7*12 = 1844, +24*2 = 1892 — ok with w=222? 
    # Actually 8 cards of 220 + 7*12 = 1844, left margin 24 → ends at 1868. Good.

    # Slicers row
    visuals_p1.append(
        visual_slicer(vid("p1", "s_type"), 24, 200, 200, 88, 20, "fact_titles", "type", "Type")
    )
    visuals_p1.append(
        visual_slicer(vid("p1", "s_year"), 236, 200, 200, 88, 21, "dim_date", "year", "Year Added")
    )
    visuals_p1.append(
        visual_slicer(
            vid("p1", "s_rating"), 448, 200, 260, 88, 22, "fact_titles", "rating", "Rating"
        )
    )
    visuals_p1.append(
        visual_slicer(
            vid("p1", "s_fresh"),
            720,
            200,
            280,
            88,
            23,
            "fact_titles",
            "content_freshness",
            "Content Freshness",
        )
    )
    visuals_p1.append(
        visual_textbox(
            vid("p1", "filter_note"),
            1020,
            220,
            860,
            48,
            24,
            "Filters apply across all visuals. Title counts use DISTINCTCOUNT to avoid bridge double-counting.",
            size=10,
            bold=False,
        )
    )

    # Main charts
    visuals_p1.append(
        visual_line(
            vid("p1", "trend"),
            24,
            304,
            920,
            360,
            30,
            "Catalog Growth by Year Added · Movie vs TV Show",
        )
    )
    visuals_p1.append(
        visual_bar(
            vid("p1", "countries"),
            960,
            304,
            460,
            360,
            31,
            "dim_country",
            "country_name",
            "Top 10 Countries",
            top_n=10,
        )
    )
    visuals_p1.append(
        visual_bar(
            vid("p1", "genres"),
            1436,
            304,
            460,
            360,
            32,
            "dim_genre",
            "genre_name",
            "Top 10 Genres",
            top_n=10,
        )
    )

    visuals_p1.append(
        visual_donut(
            vid("p1", "rating"),
            24,
            680,
            460,
            372,
            40,
            "fact_titles",
            "rating",
            "Rating Distribution",
        )
    )
    visuals_p1.append(
        visual_donut(
            vid("p1", "fresh"),
            500,
            680,
            460,
            372,
            41,
            "fact_titles",
            "content_freshness",
            "Content Freshness Mix",
        )
    )
    visuals_p1.append(
        visual_bar(
            vid("p1", "type_bar"),
            976,
            680,
            920,
            372,
            42,
            "fact_titles",
            "type",
            "Titles by Type",
            top_n=None,
        )
    )

    for v in visuals_p1:
        write_json(p1_dir / v["name"] / "visual.json", v)

    # -------- Page 2: Content Deep Dive --------
    p2 = "content_dive"
    p2_dir = RPT_PAGES / p2 / "visuals"
    write_json(RPT_PAGES / p2 / "page.json", page_shell(p2, "Content Deep Dive"))

    visuals_p2 = []
    visuals_p2.append(
        visual_textbox(
            vid("p2", "title"),
            24,
            12,
            800,
            40,
            0,
            "Content Deep Dive — Genres, Countries & Release Lag",
            size=22,
        )
    )
    visuals_p2.append(
        visual_textbox(
            vid("p2", "subtitle"),
            24,
            48,
            1100,
            28,
            1,
            "Runtime & season distributions · years-to-platform lag · title-level detail",
            size=11,
            bold=False,
        )
    )

    # Shared slicers
    visuals_p2.append(
        visual_slicer(vid("p2", "s_type"), 24, 84, 200, 88, 10, "fact_titles", "type", "Type")
    )
    visuals_p2.append(
        visual_slicer(vid("p2", "s_year"), 236, 84, 200, 88, 11, "dim_date", "year", "Year Added")
    )
    visuals_p2.append(
        visual_slicer(
            vid("p2", "s_fresh"),
            448,
            84,
            280,
            88,
            12,
            "fact_titles",
            "content_freshness",
            "Freshness",
        )
    )
    visuals_p2.append(
        visual_slicer(
            vid("p2", "s_role"),
            740,
            84,
            200,
            88,
            13,
            "bridge_title_person",
            "role",
            "Person Role",
        )
    )

    visuals_p2.append(
        visual_matrix(
            vid("p2", "genre_type"),
            24,
            188,
            620,
            340,
            20,
            "dim_genre",
            "genre_name",
            "fact_titles",
            "type",
            "Top Genres by Type",
            top_n_rows=10,
        )
    )
    visuals_p2.append(
        visual_matrix(
            vid("p2", "country_type"),
            660,
            188,
            620,
            340,
            21,
            "dim_country",
            "country_name",
            "fact_titles",
            "type",
            "Top Countries by Type",
            top_n_rows=10,
        )
    )
    visuals_p2.append(
        visual_bar(
            vid("p2", "fresh_year"),
            1296,
            188,
            600,
            340,
            22,
            "dim_date",
            "year",
            "Titles by Year · Freshness",
            series_entity="fact_titles",
            series_prop="content_freshness",
            top_n=None,
        )
    )

    visuals_p2.append(
        visual_column(
            vid("p2", "runtime"),
            24,
            544,
            460,
            240,
            30,
            "fact_titles",
            "movie_runtime_bucket",
            "Movie Runtime Distribution",
        )
    )
    visuals_p2.append(
        visual_column(
            vid("p2", "seasons"),
            500,
            544,
            460,
            240,
            31,
            "fact_titles",
            "tv_seasons_bucket",
            "TV Seasons Distribution",
        )
    )
    visuals_p2.append(
        visual_bar(
            vid("p2", "lag_type"),
            976,
            544,
            920,
            240,
            32,
            "fact_titles",
            "content_freshness",
            "Release Lag Profile by Freshness",
            series_entity="fact_titles",
            series_prop="type",
            top_n=None,
        )
    )

    # Detail table + lag KPI cards
    visuals_p2.append(
        visual_card(
            vid("p2", "avg_lag"),
            24,
            800,
            220,
            100,
            40,
            "Avg Years to Add",
            "Avg Years to Add",
        )
    )
    visuals_p2.append(
        visual_card(
            vid("p2", "new_share"),
            256,
            800,
            220,
            100,
            41,
            "New Release Share %",
            "New Release Share",
        )
    )
    visuals_p2.append(
        visual_table(
            vid("p2", "detail"),
            492,
            800,
            1404,
            256,
            42,
            "Title Detail (title · type · release · added · rating · duration · freshness · description)",
        )
    )
    # Fix table height to fit page: 800+256=1056 < 1080 ok. But cards only 100 tall - extend table up? 
    # Actually reposition: cards and table share bottom. Table height 256 from y=800 → 1056.

    for v in visuals_p2:
        write_json(p2_dir / v["name"] / "visual.json", v)

    write_json(
        RPT_PAGES / "pages.json",
        {
            "$schema": "https://developer.microsoft.com/json-schemas/fabric/item/report/definition/pagesMetadata/1.1.0/schema.json",
            "pageOrder": [p1, p2],
            "activePageName": p1,
        },
    )
    print("Report rebuilt.")


def update_setup_md() -> None:
    md = ROOT / "powerbi_data" / "POWERBI_SETUP.md"
    content = md.read_text(encoding="utf-8") if md.exists() else ""
    appendix = """

---

## PBIP Project Wiring (Movie analysis)

The `Movie analysis.pbip` semantic model is bound to these CSVs via a `DataFolder` parameter:

`E:\\Netfix Dashboard\\powerbi_data\\`

### Relationship design (implemented)

| Relationship | From (many) | To (one) | Cross-filter | Why |
|---|---|---|---|---|
| Date | `fact_titles[date_added]` | `dim_date[date]` | **Single** | Standard fact→date; enables time intelligence |
| Country dim | `bridge_title_country[country_id]` | `dim_country[country_id]` | **Single** | Dim filters bridge |
| Country fact | `bridge_title_country[show_id]` | `fact_titles[show_id]` | **Both** | Required so country → bridge → fact; avoids filter dead-end |
| Genre dim | `bridge_title_genre[genre_id]` | `dim_genre[genre_id]` | **Single** | Dim filters bridge |
| Genre fact | `bridge_title_genre[show_id]` | `fact_titles[show_id]` | **Both** | Same M:M bridge pattern |
| Person dim | `bridge_title_person[person_id]` | `dim_person[person_id]` | **Single** | Dim filters bridge |
| Person fact | `bridge_title_person[show_id]` | `fact_titles[show_id]` | **Both** | Same M:M bridge pattern |

Bidirectional filtering is used **only** on bridge↔fact sides. Country/genre bridges are hidden; `bridge_title_person[role]` stays visible for Director/Cast slicing. Surrogate keys (`*_id`, bridge `show_id`) are hidden.

### Measures

All core measures live in `_Measures` (display folders `01`–`04`). Always prefer `[Total Titles]` (= `DISTINCTCOUNT(fact_titles[show_id])`) on visuals that can be sliced by genre/country/person.

### Manual steps in Power BI Desktop

1. Open `Movie analysis.pbip` in Power BI Desktop (recent version with PBIR + TMDL support).
2. If prompted about unapplied changes / schema, click **Apply changes** / **Refresh**.
3. Confirm `DataFolder` parameter points at `...\\powerbi_data\\` (trailing slash).
4. **Model view**: verify 7 relationships, `dim_date` marked as date table (auto date/time off).
5. **Report view**: validate both pages render; set any Top N visuals if a TopN filter needs UI confirmation.
6. Save the PBIP after first successful refresh so local cache aligns.
"""
    if "## PBIP Project Wiring" not in content:
        md.write_text(content.rstrip() + appendix, encoding="utf-8")
        print("POWERBI_SETUP.md updated.")
    else:
        print("POWERBI_SETUP.md already has PBIP section.")


def main() -> None:
    build_semantic_model()
    build_report()
    update_setup_md()
    print("Done.")


if __name__ == "__main__":
    main()
