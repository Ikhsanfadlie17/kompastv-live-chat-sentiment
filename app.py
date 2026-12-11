import os
import threading
from datetime import datetime, timedelta, timezone
from fractions import Fraction

import streamlit as st

import live_chat as chat


WIB = timezone(timedelta(hours=7))
DEMO = "Demo sintetis"
LIVE = "Live chat"
SNAPSHOT = "Cuplikan chat"


class Recorder:
    def __init__(self):
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.thread = None

    def running(self):
        return self.thread is not None and self.thread.is_alive()

    def start(self, key):
        with self.lock:
            if not self.running():
                self.stop.clear()
                self.thread = threading.Thread(
                    target=chat.capture, args=(chat.LIVE_DB, key, self.stop), daemon=True
                )
                self.thread.start()


@st.cache_resource
def start_workers():
    chat.initialize(chat.LIVE_DB)
    chat.seed_snapshot()
    recorder = Recorder()
    key = os.environ.get("YOUTUBE_API_KEY", "").strip()
    if key:
        recorder.start(key)
    threading.Thread(target=chat.analyze_forever, args=(threading.Event(),), daemon=True).start()
    return recorder


def display_time(timestamp):
    return datetime.fromisoformat(timestamp).astimezone(WIB).strftime("%H:%M:%S WIB")


def display_percent(count, total):
    if not total:
        return "—"
    tenths = round(Fraction(1000 * count, total))
    return f"{tenths // 10},{tenths % 10}%"


def render_trend(trend, source):
    st.subheader("Tren dukungan")
    st.caption("Proporsi kumulatif per menit, berdasarkan waktu pesan dikirim (WIB).")
    if not trend:
        if source == SNAPSHOT:
            st.info("Waktu pengiriman per pesan tidak tersedia untuk cuplikan ini.")
        else:
            st.info("Grafik muncul setelah ada penilaian positif dari pesan dengan waktu pengiriman.")
        return

    points, table = [], []
    names = list(chat.CANDIDATES.values())
    for minute, amran, sugiono in trend:
        wib = datetime.fromisoformat(minute).astimezone(WIB).strftime("%d/%m %H:%M WIB")
        total = amran + sugiono
        points.extend(
            {"minute": minute, "wib": wib, "candidate": name, "share": count / total,
             "positive": count, "total": total, "display_share": display_percent(count, total)}
            for name, count in zip(names, (amran, sugiono), strict=True)
        )
        table.append({"Waktu": wib, "Amran": display_percent(amran, total),
                      "Sugiono": display_percent(sugiono, total), "Total positif": total})

    mark = {"type": "point", "filled": True, "size": 52}
    if len(trend) > 1:
        mark = {"type": "line", "point": {"filled": True, "size": 36},
                "strokeWidth": 2.5, "interpolate": "step-after"}
    st.vega_lite_chart(
        spec={
            "description": "Proporsi kumulatif penilaian positif Andi Amran Sulaiman dan Sugiono menurut waktu.",
            "data": {"values": points},
            "height": 310,
            "mark": mark,
            "encoding": {
                "x": {"field": "minute", "type": "temporal", "scale": {"type": "utc", "nice": False},
                      "title": "Waktu (WIB)", "axis": {"grid": False, "tickCount": 6,
                      "labelExpr": "utcFormat(toDate(+datum.value + 25200000), '%H:%M')"}},
                "y": {"field": "share", "type": "quantitative", "title": "Porsi dukungan",
                      "scale": {"domain": [0, 1]}, "axis": {"format": ".0%",
                      "values": [0, 0.25, 0.5, 0.75, 1]}},
                "color": {"field": "candidate", "type": "nominal",
                          "scale": {"domain": names, "range": ["#149883", "#7279DE"]},
                          "legend": {"title": None, "orient": "bottom", "columns": 1}},
                "strokeDash": {"field": "candidate", "type": "nominal",
                               "scale": {"domain": names, "range": [[1, 0], [7, 4]]},
                               "legend": None},
                "tooltip": [
                    {"field": "wib", "title": "Waktu"},
                    {"field": "candidate", "title": "Calon"},
                    {"field": "display_share", "title": "Porsi"},
                    {"field": "positive", "type": "quantitative", "title": "Positif untuk calon"},
                    {"field": "total", "type": "quantitative", "title": "Total positif"},
                ],
            },
            "config": {"view": {"stroke": None}},
        },
        width="stretch",
    )
    with st.expander("Data grafik"):
        st.dataframe(table, hide_index=True, width="stretch")


@st.fragment(run_every="5s")
def results(source):
    data = chat.summary({LIVE: chat.LIVE_DB, SNAPSHOT: chat.SNAPSHOT_DB, DEMO: chat.DEMO_DB}[source])
    state = data["state"]
    if source == LIVE:
        status = state.get("capture_status", "Menunggu API key YouTube")
        latest = state.get("last_poll")
        timing = f" · Respons YouTube {display_time(latest)}" if latest else ""
        st.markdown(f"**{status}**{timing}")
        if not state.get("capture_status"):
            st.caption("Buka panel samping Perekaman live chat untuk mulai.")
        if state.get("capture_note"):
            st.caption(state["capture_note"])
    elif source == DEMO:
        st.info("Data simulasi. Pesan dan waktu pengiriman pada demo dibuat untuk mencoba dashboard.")
    else:
        st.info("Cuplikan tetap dari panel live KompasTV pada 11 Desember 2026.")

    st.subheader("Porsi dukungan")
    positives = {key: data["candidates"][key]["positif"] for key in chat.CANDIDATES}
    total_positive = sum(positives.values())
    left, right, activity = st.columns(3, gap="small")
    for column, (key, name) in zip((left, right), chat.CANDIDATES.items(), strict=True):
        with column.container(border=True):
            st.metric(name, display_percent(positives[key], total_positive))
            st.caption(f"{positives[key]:,} dari {total_positive:,} penilaian positif")
    processed = data["captured"] - data["pending"]
    with activity.container(border=True):
        st.metric("Pesan terekam", f"{data['captured']:,}")
        st.caption(f"{processed:,} diproses · {data['pending']:,} menunggu")

    with st.container(border=True):
        render_trend(data["trend"], source)

    with st.expander("Cara membaca angka"):
        st.markdown(
            "Porsi dukungan membagi penilaian positif untuk tiap calon dengan total penilaian positif kedua calon. "
            "Satu pesan yang positif terhadap keduanya memberi masing-masing satu penilaian positif. "
            "Hasil menggambarkan pesan yang tercatat di dashboard. "
            "Akurasi model Naive Bayes pada chat pemilihan ini belum diukur."
        )


st.set_page_config(page_title="Dukungan Wapres · Live Chat KompasTV", layout="wide", initial_sidebar_state="collapsed")
st.markdown(
    """<style>
    [data-testid="stMainBlockContainer"] {max-width: 76rem; padding-top: 2.25rem;}
    [data-testid="stMetricValue"] {font-variant-numeric: tabular-nums;}
    [data-testid="stMetricLabel"] p {white-space: normal;}
    @media (max-width: 640px) {
        [data-testid="stMainBlockContainer"] {padding-top: 1.5rem;}
    }
    </style>""",
    unsafe_allow_html=True,
)
recorder = start_workers()

st.title("Dukungan cawapres")
st.caption("Live chat KompasTV · Sidang Paripurna MPR · 11 Desember 2026")
options = [LIVE, DEMO]
if (chat.ROOT / "snapshot-kompastv.txt").is_file():
    options.append(SNAPSHOT)
source = st.radio("Sumber data", options, horizontal=True,
                  index=0 if recorder.running() or chat.summary(chat.LIVE_DB)["captured"] else 1)
with st.sidebar:
    st.header("Perekaman live chat")
    st.caption("Pengambilan pesan dari YouTube Data API v3. Dashboard diperbarui setiap lima detik.")
    st.markdown(f"[Buka siaran KompasTV]({chat.VIDEO_URL})")
    with st.form("record", clear_on_submit=True):
        api_key = st.text_input("API key YouTube", type="password").strip()
        submitted = st.form_submit_button("Mulai rekam")
    if submitted:
        if api_key:
            recorder.start(api_key)
        else:
            st.warning("Masukkan API key YouTube dari proyek yang mengaktifkan YouTube Data API v3.")
    if st.button("Hentikan perekaman"):
        recorder.stop.set()

if source == DEMO:
    chat.seed_demo()
results(source)
