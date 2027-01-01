"""Manager dashboard: `streamlit run dashboard/app.py`.

Reads the same SQLite database the parser writes; never writes to it except through the
"Run now" button, which starts the regular CLI in a subprocess.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pandas as pd
import plotly.express as px
import streamlit as st

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from serp_parser.cli import estimate_cost  # noqa: E402
from serp_parser.config import load_settings  # noqa: E402
from serp_parser.db import Database  # noqa: E402

st.set_page_config(page_title="SERP-радар: площадки для размещения", page_icon="🎯", layout="wide")

st.markdown(
    """
    <style>
      .block-container {padding-top: 3rem;}
      .chip {display:inline-block; padding:2px 10px; margin:2px 4px 2px 0; border-radius:12px;
             background:#eef2ff; color:#3730a3; font-size:0.85rem;}
      .chip.ok {background:#dcfce7; color:#166534;} .chip.no {background:#fee2e2; color:#991b1b;}
      .chip.unk {background:#f3f4f6; color:#374151;}
      .muted {color:#6b7280; font-size:0.85rem;}
    </style>
    """,
    unsafe_allow_html=True,
)

def fmt(v, empty: str = "—") -> str:
    return empty if v is None or (isinstance(v, float) and pd.isna(v)) or v == "" else str(v)


SITE_TYPE_RU = {
    "affiliate_review": "Обзорник / рейтинг", "sponsored_media": "Спонсорский материал в СМИ",
    "parasite_seo": "Чужой/захваченный домен", "casino_operator": "Казино-оператор", "news_media": "Новости / СМИ",
    "encyclopedia": "Энциклопедия", "forum": "Форум", "government": "Госсайт", "regulator": "Регулятор",
    "social": "Соцсеть", "video_platform": "Видео", "app_store": "Магазин приложений", "other": "Другое",
}
REL_RU = {1: "✅ да", 0: "❌ нет", None: "❔ не ясно"}

settings = load_settings()


@st.cache_resource
def get_db(path: str) -> Database:
    return Database(path)


db = get_db(str(settings.db_path))


@st.cache_data(ttl=30)
def load(db_mtime: float) -> dict[str, pd.DataFrame]:
    q = lambda sql: pd.read_sql_query(sql, db.conn)  # noqa: E731
    serp = q("""
        SELECT s.run_date, s.keyword, k.cluster, s.position, s.url, s.domain, s.title,
               l.relevant, l.site_type, l.confidence, l.brands, l.contact_email, l.contact_url, l.reason
        FROM serp_results s LEFT JOIN keywords k ON k.keyword = s.keyword LEFT JOIN labels l ON l.url = s.url
    """)
    labels = q("SELECT l.*, p.fetch_status, p.fetch_method, p.error AS fetch_error FROM labels l "
               "LEFT JOIN pages p ON p.url = l.url")
    aff = q("SELECT * FROM affiliate_links")
    runs = q("SELECT * FROM runs ORDER BY started_at DESC")
    errors = q("SELECT * FROM errors ORDER BY id DESC LIMIT 200")
    for df in (serp, labels):
        df["brands_list"] = df["brands"].apply(lambda b: json.loads(b) if isinstance(b, str) and b else [])
        df["relevant"] = df["relevant"].astype("Int64")
    return {"serp": serp, "labels": labels, "aff": aff, "runs": runs, "errors": errors}


mtime = settings.db_path.stat().st_mtime if settings.db_path.exists() else 0.0
data = load(mtime)
serp, labels, aff, runs, errors = (data[k] for k in ("serp", "labels", "aff", "runs", "errors"))

# ---------------------------------------------------------------- sidebar
with st.sidebar:
    st.title("🎯 SERP-радар")
    st.caption("Google.ca · mobile · EN · топ-10")

    dates = sorted(serp["run_date"].unique(), reverse=True)
    if not dates:
        st.info("В базе ещё нет данных. Запустите первый прогон кнопкой ниже.")
    date = st.selectbox("Дата выдачи", dates, index=0) if dates else None

    keywords = list(dict.fromkeys(serp.sort_values("keyword")["keyword"]))
    kw_sel = st.multiselect("Ключи", keywords, placeholder="Все ключи")
    rel_sel = st.radio("Релевантность", ["Все", "Только релевантные", "Нерелевантные", "Не определено"],
                       horizontal=False)
    domain_q = st.text_input("Поиск по домену", placeholder="например, casino.org")

    st.divider()
    st.subheader("Прогон")
    dry = st.checkbox("Без выгрузки в Google Sheets", value=not settings.sheets_enabled)
    limit = st.number_input("Лимит новых URL для LLM (0 = без лимита)", min_value=0, value=0, step=5)
    if st.button("▶ Запустить сейчас", width="stretch", type="primary"):
        cmd = [sys.executable, "-m", "serp_parser", "run"] + (["--dry-run"] if dry else []) + \
              (["--limit", str(limit)] if limit else [])
        with st.status("Идёт прогон…", expanded=True) as box:
            proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
            st.code((proc.stdout + proc.stderr)[-4000:] or "(нет вывода)")
            box.update(label="Готово" if proc.returncode == 0 else "Прогон завершился с ошибкой",
                       state="complete" if proc.returncode == 0 else "error")
        st.cache_data.clear()
    st.caption(f"SERP: **{settings.serp_provider}** · LLM: **{settings.llm_provider}**")
    if settings.serp_provider == "mock" or settings.llm_provider == "mock":
        st.warning("Демо-режим: нет API-ключей, данные взяты из тестовых фикстур.")

if not dates:
    st.stop()


def apply_filters(df: pd.DataFrame) -> pd.DataFrame:
    if kw_sel and "keyword" in df:
        df = df[df["keyword"].isin(kw_sel)]
    if rel_sel == "Только релевантные":
        df = df[df["relevant"] == 1]
    elif rel_sel == "Нерелевантные":
        df = df[df["relevant"] == 0]
    elif rel_sel == "Не определено":
        df = df[df["relevant"].isna()]
    if domain_q:
        df = df[df["domain"].str.contains(domain_q.strip().lower(), na=False)]
    return df


today = serp[serp["run_date"] == date]
today_urls = labels[labels["url"].isin(today["url"])]

# ---------------------------------------------------------------- KPIs
st.markdown(f"## Площадки для размещения в выдаче Google.ca · {date}")
last_run = runs.iloc[0] if len(runs) else None
c1, c2, c3, c4, c5 = st.columns(5)
c1.metric("Уникальных URL в выдаче", today["url"].nunique())
c2.metric("Релевантных площадок", int((today_urls["relevant"] == 1).sum()))
c3.metric("С email для связи", int(today_urls["contact_email"].notna().sum()))
c4.metric("Брендов упомянуто", len({b for bl in today_urls["brands_list"] for b in bl}))
if last_run is not None:
    cost = estimate_cost(last_run["serp_provider"], last_run["llm_provider"], int(last_run["serp_requests"] or 0),
                         int(last_run["llm_input_tokens"] or 0), int(last_run["llm_output_tokens"] or 0))
    c5.metric("Последний прогон", str(last_run["status"]).upper(), f"${cost:.3f}", delta_color="off")

tab_serp, tab_sites, tab_hist, tab_brands, tab_runs = st.tabs(
    ["📋 Выдача", "🏷 Сайты", "📈 История позиций", "🎰 Бренды", "⚙️ Прогоны и ошибки"])

# ---------------------------------------------------------------- SERP
with tab_serp:
    view = apply_filters(today).sort_values(["keyword", "position"])
    view = view.assign(
        relevant_ru=view["relevant"].map(lambda v: REL_RU[None if pd.isna(v) else int(v)]),
        type_ru=view["site_type"].map(lambda t: SITE_TYPE_RU.get(t, t or "")),
        brands_str=view["brands_list"].map(", ".join),
    )
    st.caption(f"{len(view)} строк · {date}")
    st.dataframe(
        view[["keyword", "position", "domain", "url", "relevant_ru", "type_ru", "confidence", "brands_str",
              "contact_email", "reason"]],
        hide_index=True, width="stretch", height=560,
        column_config={
            "keyword": "Ключ", "position": st.column_config.NumberColumn("Поз.", width="small"),
            "domain": "Домен", "url": st.column_config.LinkColumn("URL", width="medium"),
            "relevant_ru": "Релевантен", "type_ru": "Тип сайта",
            "confidence": st.column_config.ProgressColumn("Уверенность", min_value=0, max_value=1, format="%.2f"),
            "brands_str": "Бренды", "contact_email": "Email", "reason": st.column_config.TextColumn("Почему", width="large"),
        },
    )

# ---------------------------------------------------------------- Sites
with tab_sites:
    agg = (today.groupby("url").agg(domain=("domain", "first"), best=("position", "min"),
                                    keywords=("keyword", lambda s: len(set(s))))
           .reset_index().merge(labels, on="url", how="left"))
    agg = apply_filters(agg).sort_values(["relevant", "keywords", "best"], ascending=[False, False, True])
    left, right = st.columns([3, 2], gap="large")
    with left:
        st.dataframe(
            agg.assign(relevant_ru=agg["relevant"].map(lambda v: REL_RU[None if pd.isna(v) else int(v)]),
                       brands_str=agg["brands_list"].map(lambda b: ", ".join(b) if isinstance(b, list) else ""))
            [["domain", "relevant_ru", "keywords", "best", "brands_str", "contact_email", "url"]],
            hide_index=True, width="stretch", height=520,
            column_config={"domain": "Домен", "relevant_ru": "Релевантен", "keywords": "Ключей в топе",
                           "best": "Лучшая поз.", "brands_str": "Бренды", "contact_email": "Email",
                           "url": st.column_config.LinkColumn("URL")},
        )
    with right:
        if agg.empty:
            st.info("Нет сайтов под выбранные фильтры.")
        else:
            pick = st.selectbox("Карточка сайта", agg["url"], format_func=lambda u: agg.set_index("url").loc[u, "domain"]
                                + "  ·  " + u.split("//", 1)[-1][:60])
            row = agg.set_index("url").loc[pick]
            rel = None if pd.isna(row["relevant"]) else int(row["relevant"])
            cls = {1: "ok", 0: "no", None: "unk"}[rel]
            st.markdown(f"### {row['domain']}")
            st.markdown(f"<span class='chip {cls}'>{REL_RU[rel]}</span>"
                        f"<span class='chip'>{SITE_TYPE_RU.get(row['site_type'], row['site_type'] or '—')}</span>"
                        f"<span class='chip unk'>уверенность {fmt(row['confidence'])}</span>",
                        unsafe_allow_html=True)
            st.markdown(f"**Почему:** {fmt(row['reason'])}")
            brands = row["brands_list"] if isinstance(row["brands_list"], list) else []
            st.markdown("**Бренды на странице:** " + (" ".join(f"<span class='chip'>{b}</span>" for b in brands)
                                                      or "—"), unsafe_allow_html=True)
            st.markdown(f"**Email:** {fmt(row['contact_email'])}  \n"
                        f"**Страница контактов:** {fmt(row['contact_url'])}  \n"
                        f"<span class='muted'>источник контакта: {fmt(row['contact_source'])} · "
                        f"загрузка: {fmt(row['fetch_status'], 'не требовалась')} {fmt(row['fetch_method'], '')} · "
                        f"разметка: {fmt(row['label_source'])}</span>", unsafe_allow_html=True)
            pos = today[today["url"] == pick][["keyword", "position"]].sort_values("position")
            st.markdown("**Позиции сегодня:**")
            st.dataframe(pos, hide_index=True, width="stretch",
                         column_config={"keyword": "Ключ", "position": "Позиция"})
            links = aff[aff["url"] == pick]
            if len(links):
                st.markdown("**Куда ведут партнёрские ссылки:**")
                st.dataframe(links[["anchor", "brand", "final_domain", "hops", "status"]], hide_index=True,
                             width="stretch")

# ---------------------------------------------------------------- History
with tab_hist:
    kw = st.selectbox("Ключ", keywords, index=0, key="hist_kw")
    hist = serp[serp["keyword"] == kw]
    if domain_q:
        hist = hist[hist["domain"].str.contains(domain_q.strip().lower(), na=False)]
    if rel_sel == "Только релевантные":
        hist = hist[hist["relevant"] == 1]
    if hist["run_date"].nunique() < 2:
        st.info("История появится после второго дня прогонов (запуск раз в день по cron / GitHub Actions).")
    fig = px.line(hist.sort_values("run_date"), x="run_date", y="position", color="domain", markers=True,
                  hover_data=["url", "title"], labels={"run_date": "Дата", "position": "Позиция", "domain": "Домен"})
    fig.update_yaxes(autorange="reversed", dtick=1, range=[10.5, 0.5])
    fig.update_xaxes(type="category")
    fig.update_layout(height=520, legend=dict(orientation="h", y=-0.2), margin=dict(l=10, r=10, t=10, b=10))
    st.plotly_chart(fig, width="stretch")
    pivot = hist.pivot_table(index="domain", columns="run_date", values="position", aggfunc="min")
    st.dataframe(pivot, width="stretch")

# ---------------------------------------------------------------- Brands
with tab_brands:
    st.caption("На скольких релевантных площадках из сегодняшней выдачи упомянут бренд — "
               "это карта того, где уже размещаются конкуренты.")
    rel_today = today_urls[today_urls["relevant"] == 1]
    exploded = rel_today[["url", "brands_list"]].explode("brands_list").dropna()
    if exploded.empty:
        st.info("Пока нет брендов на релевантных площадках.")
    else:
        counts = exploded.groupby("brands_list")["url"].nunique().sort_values(ascending=True).tail(25)
        fig = px.bar(counts, orientation="h", labels={"value": "Площадок", "brands_list": "Бренд"})
        fig.update_xaxes(dtick=1)
        fig.update_layout(showlegend=False, height=max(300, 28 * len(counts)), margin=dict(l=10, r=10, t=10, b=10))
        st.plotly_chart(fig, width="stretch")

# ---------------------------------------------------------------- Runs
with tab_runs:
    st.dataframe(runs, hide_index=True, width="stretch")
    st.markdown("**Последние ошибки**")
    st.dataframe(errors, hide_index=True, width="stretch")
