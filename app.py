"""
Block Trade Headlines — auto-refreshing Streamlit app.

Setup: see gmail_api_setup.md. Requires credentials.json + token.json in this folder.
Run: streamlit run app.py
"""
import time
import hashlib
import base64
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo
import streamlit as st
from gmail_poll import get_all_headlines

st.set_page_config(page_title="Block Trade Headlines", layout="wide")


REFRESH_SECONDS = 60
SOUND_FILE = Path(__file__).with_name("10-billion.mp3")


def play_notification_sound():
    """Play the uploaded alert sound. A visible player is avoided."""
    if not SOUND_FILE.exists():
        st.warning("Notification sound file 10-billion.mp3 was not found.")
        return
    audio_b64 = base64.b64encode(SOUND_FILE.read_bytes()).decode()
    # A fresh component key/content nonce forces the browser to create a new
    # audio element for every alert/test. playsinline improves browser support.
    nonce = time.time_ns()
    st.components.v1.html(
        f"""
        <audio id="block-alert-{nonce}" preload="auto" playsinline>
          <source src="data:audio/mpeg;base64,{audio_b64}" type="audio/mpeg">
        </audio>
        <script>
          const audio = document.getElementById("block-alert-{nonce}");
          audio.volume = 1.0;
          audio.play().catch(() => {{
            // Browsers can block autoplay until the page has had a user gesture.
            // The test button provides that gesture; show the player only if
            // playback is still blocked so the user can enable audio manually.
            audio.controls = true;
            audio.style.width = "1px";
            audio.style.height = "1px";
          }});
        </script>
        """,
        height=0,
    )

st.title("Block Trade Headlines")

# --- Sidebar controls ---
with st.sidebar:
    st.header("Settings")
    today_et = datetime.now(ZoneInfo("America/New_York")).date()
    trade_date = st.date_input("Trade date (ET)", value=today_et, max_value=today_et)
    notifications_on = st.checkbox("Sound notification for new blocks", value=True)
    test_sound = st.button("🔊 Test notification sound")
    if test_sound:
        play_notification_sound()
    manual_refresh = st.button("Refresh now")
    st.caption("Live feed checks automatically every 60 seconds.")


# --- Session state for tracking seen emails ---
if "seen_ids" not in st.session_state:
    st.session_state.seen_ids = set()
if "alerts_initialized" not in st.session_state:
    st.session_state.alerts_initialized = False
if "last_headlines" not in st.session_state:
    st.session_state.last_headlines = {}
if "last_trade_rows" not in st.session_state:
    st.session_state.last_trade_rows = []
if "last_checked" not in st.session_state:
    st.session_state.last_checked = None

# --- Live polling ---
@st.fragment(run_every=REFRESH_SECONDS)
def live_block_feed():
    error = None
    try:
        headlines, new_ids, all_ids, trade_rows = get_all_headlines(
            trade_date=trade_date,
            seen_ids=st.session_state.seen_ids
        )
        st.session_state.last_headlines = headlines
        st.session_state.last_trade_rows = trade_rows
        st.session_state.seen_ids.update(all_ids)
        st.session_state.last_checked = time.strftime("%H:%M:%S")
        # On the first load/reload, establish today's existing emails as the baseline.
        # Only alert for IDs that appear on a later poll in the same Streamlit session.
        if st.session_state.alerts_initialized and new_ids:
            st.toast(f"{len(new_ids)} new block trade email(s) found", icon="📬")
            if notifications_on:
                play_notification_sound()
        st.session_state.alerts_initialized = True
    except FileNotFoundError:
        error = "credentials.json or token.json not found. Follow gmail_api_setup.md first."
    except Exception as e:
        error = f"Error fetching from Gmail: {e}"
    
    if error:
        st.error(error)
    else:
        st.caption(f"Last checked: {st.session_state.last_checked} · trade date {trade_date.strftime('%d/%m/%Y')} ET")
    
        headlines = st.session_state.last_headlines
        if not headlines:
            st.info("No block trades found for this ET date.")
        else:
            # Build plain-text version for easy copy-paste to clients
            full_text_parts = []
            for category, items in headlines.items():
                full_text_parts.append(category)
                full_text_parts.append("")
                for h in items:
                    full_text_parts.append(f"* {h['line']}")
                full_text_parts.append("")
            full_text = "\n".join(full_text_parts).strip()
    
            # CME-style view. Group spread legs together so it is visually clear
            # that rows sharing a spread timestamp belong to one block trade.
            st.subheader("Block Trades")
            rows = st.session_state.last_trade_rows
            display_groups = []
            used_spreads = set()
    
            for r in rows:
                if r["type"].strip().lower() == "spread":
                    spread_key = (r.get("email_id"), r["ct_dt"])
                    if spread_key in used_spreads:
                        continue
                    used_spreads.add(spread_key)
                    group = [
                        x for x in rows
                        if x["type"].strip().lower() == "spread" and (x.get("email_id"), x["ct_dt"]) == spread_key
                    ]
                    display_groups.append(("spread", group))
                else:
                    display_groups.append(("single", [r]))
    
            # Label the columns using the selected trade date's actual time zones.
            # DST transitions differ between the US and UK.
            date_for_label = datetime.combine(trade_date, datetime.min.time())
            et_label = date_for_label.replace(tzinfo=ZoneInfo("America/New_York")).strftime("%Z")
            uk_label = date_for_label.replace(tzinfo=ZoneInfo("Europe/London")).strftime("%Z")
            time_column = f"Time ({et_label}/{uk_label})"

            last_section = None
            for group_type, group in display_groups:
                if group_type == "spread":
                    st.markdown(
                        f"**Spread trade · {group[0]['time_et']} ET · {len(group)} legs**"
                    )
                    last_section = "spread"
                elif last_section != "futures":
                    st.markdown("**Futures**")
                    last_section = "futures"
    
                table_rows = []
                for r in group:
                    table_rows.append({
                        time_column: f"{r['time_et']}/{r['time_bst']}",
                        "Type": r["type"],
                        "Product": r["product"],
                        "Symbol": r["sym"],
                        "Qty": r["qty_raw"],
                        "C/P & Strike": r["cp_strike"] or "",
                        "B/S": r["side"],
                        "Price": r["price"].replace("-", "'"),
                    })
    
                st.dataframe(
                    table_rows,
                    use_container_width=True,
                    hide_index=True,
                    column_order=[time_column, "Type", "Product", "Symbol", "Qty", "C/P & Strike", "B/S", "Price"],
                )
    
            st.divider()
            headline_key = hashlib.sha1(full_text.encode("utf-8")).hexdigest()[:12]
            st.text_area(
                "Copy for headline",
                value=full_text,
                height=300,
                key=f"headline_copy_{headline_key}",
            )
    
    

live_block_feed()

if manual_refresh:
    st.rerun()
