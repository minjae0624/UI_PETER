# app.py
from flask import Flask, render_template, request, jsonify, session, redirect, url_for
from flask_cors import CORS
import pymysql
from datetime import datetime, timedelta

from collections import defaultdict
import math
from bisect import bisect_left

import numpy as np
from statsmodels.tsa.seasonal import STL

# =========================
# 1) APP SETUP
# =========================
app = Flask(__name__)
CORS(app)

app.secret_key = "amyssecret"  # replace later with a secure key

db_config = {
    "host": "100.109.246.87",
    "user": "minjae",
    "password": "0624",
    "database": "hbiui2"
}

EMOTION_MAPPING = {
    "Very Negative": 1,
    "Negative": 2,
    "Neutral": 3,
    "Positive": 4,
    "Very Positive": 5
}

def dt_to_iso(dt):
    """Convert datetime (or None) to ISO string for JSON responses."""
    if dt is None:
        return None
    # pymysql returns datetime objects for DATETIME columns
    try:
        return dt.isoformat()
    except Exception:
        return str(dt)


def json_safe(obj):
    """
    Recursively converts datetime objects inside dict/list structures to ISO strings.
    """
    if isinstance(obj, dict):
        return {k: json_safe(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [json_safe(v) for v in obj]
    # datetime check
    if hasattr(obj, "isoformat"):
        try:
            return obj.isoformat()
        except Exception:
            return str(obj)
    return obj

# =========================
# 2) DB CONNECTION
# =========================
def get_db_connection():
    try:
        return pymysql.connect(**db_config)
    except Exception as e:
        print(f"Database connection error: {e}")
        return None

# =========================
# 3) TIME WINDOW PARSING
# =========================
def parse_window(window_str: str) -> timedelta:
    """
    Supports: 15m, 30m, 60m, 6h, 24h
    Default: 30m
    """
    if not window_str:
        return timedelta(minutes=30)

    window_str = window_str.strip().lower()
    try:
        if window_str.endswith("m"):
            return timedelta(minutes=int(window_str[:-1]))
        if window_str.endswith("h"):
            return timedelta(hours=int(window_str[:-1]))
    except Exception:
        pass

    return timedelta(minutes=30)


from datetime import timezone

def get_time_range(window_str: str):
    delta = parse_window(window_str)

    # IMPORTANT: use naive UTC to match MySQL DATETIME
    #end_ts = datetime.utcnow()
    end_ts = datetime.now()

    start_ts = end_ts - delta

    return start_ts, end_ts

# =========================
# 4) BASIC DATA RETRIEVAL HELPERS
# =========================
def fetch_users(zone: str = "all"):
    """
    Returns occupants (id, username, zone).
    """
    conn = get_db_connection()
    if not conn:
        return []

    try:
        with conn.cursor() as cur:
            if zone and zone != "all":
                cur.execute(
                    "SELECT id, username, zone FROM newusers WHERE zone = %s ORDER BY username ASC",
                    (zone,)
                )
            else:
                cur.execute(
                    "SELECT id, username, zone FROM newusers ORDER BY zone ASC, username ASC"
                )
            return cur.fetchall()
    finally:
        conn.close()

def fetch_comfort_health_feedback(zone: str = "all", window: str = "30m"):
    """
    Returns comfort & health feedback as DICTS (normalized).
    SAFE for tuple-based DB rows.
    """

    start_ts, end_ts = get_time_range(window)

    conn = get_db_connection()
    if not conn:
        return []

    try:
        with conn.cursor() as cur:
            if zone and zone != "all":
                cur.execute(
                    """
                    SELECT chf.user_id, u.username, u.zone,
                           chf.comfort_level, chf.health_level, chf.timestamp
                    FROM comfort_health_feedback chf
                    JOIN newusers u ON u.id = chf.user_id
                    WHERE u.zone = %s AND chf.timestamp BETWEEN %s AND %s
                    ORDER BY chf.timestamp ASC
                    """,
                    (zone, start_ts, end_ts)
                )
            else:
                cur.execute(
                    """
                    SELECT chf.user_id, u.username, u.zone,
                           chf.comfort_level, chf.health_level, chf.timestamp
                    FROM comfort_health_feedback chf
                    JOIN newusers u ON u.id = chf.user_id
                    WHERE chf.timestamp BETWEEN %s AND %s
                    ORDER BY chf.timestamp ASC
                    """,
                    (start_ts, end_ts)
                )

            rows = cur.fetchall()
            out = []

            for r in rows:
                # tuple format:
                # (user_id, username, zone, comfort, health, timestamp)
                out.append({
                    "user_id": r[0],
                    "username": r[1],
                    "zone": r[2],
                    "comfort_level": r[3],
                    "health_level": r[4],
                    "timestamp": r[5]
                })

            return out

    finally:
        conn.close()

def fetch_emotion_feedback(zone: str = "all", window: str = "30m"):
    """
    Returns emotion feedback rows with numeric emotion_level.
    SAFE for tuple-based DB rows.
    """

    start_ts, end_ts = get_time_range(window)

    conn = get_db_connection()
    if not conn:
        return []

    try:
        with conn.cursor() as cur:
            if zone and zone != "all":
                cur.execute(
                    """
                    SELECT mf.user_id, u.username, u.zone,
                           mf.feedback, mf.timestamp
                    FROM mental_feedback mf
                    JOIN newusers u ON u.id = mf.user_id
                    WHERE u.zone = %s AND mf.timestamp BETWEEN %s AND %s
                    ORDER BY mf.timestamp ASC
                    """,
                    (zone, start_ts, end_ts)
                )
            else:
                cur.execute(
                    """
                    SELECT mf.user_id, u.username, u.zone,
                           mf.feedback, mf.timestamp
                    FROM mental_feedback mf
                    JOIN newusers u ON u.id = mf.user_id
                    WHERE mf.timestamp BETWEEN %s AND %s
                    ORDER BY mf.timestamp ASC
                    """,
                    (start_ts, end_ts)
                )

            rows = cur.fetchall()
            out = []

            for r in rows:
                # tuple format:
                # (user_id, username, zone, feedback, timestamp)
                emotion_text = r[3]
                out.append({
                    "user_id": r[0],
                    "username": r[1],
                    "zone": r[2],
                    "feedback": emotion_text,
                    "emotion_level": EMOTION_MAPPING.get(emotion_text),
                    "timestamp": r[4]
                })

            return out

    finally:
        conn.close()

def fetch_sensor_ieq(zone: str = "all", window: str = "30m"):
    """
    Returns IEQ sensor rows from device_2960096104 using created_at.

    SAFE for both:
    - dict rows (DictCursor)
    - tuple rows (default cursor)
    """

    start_ts, end_ts = get_time_range(window)

    conn = get_db_connection()
    if not conn:
        return []

    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT created_at,
                       temp,
                       humidity,
                       voc,
                       co2,
                       pm2_5,
                       pm1,
                       pressure,
                       radon_shc
                FROM device_2960096104
                WHERE created_at BETWEEN %s AND %s
                ORDER BY created_at ASC
                """,
                (start_ts, end_ts)
            )

            #rows = cur.fetchall()
            rows = list(cur.fetchall())

            # --- extract temps safely ---
            temps = []
            for r in rows:
                if isinstance(r, dict):
                    t = r.get("temp")
                else:
                    # tuple index: (created_at, temp, ...)
                    t = r[1]

                if t is not None:
                    try:
                        temps.append(float(t))
                    except Exception:
                        pass

            # --- convert Celsius -> Fahrenheit if needed ---
            if temps:
                typical = sorted(temps)[len(temps) // 2]
                if typical < 45:  # likely Celsius
                    for i, r in enumerate(rows):
                        if isinstance(r, dict):
                            if r.get("temp") is not None:
                                r["temp"] = round(float(r["temp"]) * 9 / 5 + 32, 2)
                        else:
                            # rebuild tuple with converted temp
                            r = list(r)
                            r[1] = round(float(r[1]) * 9 / 5 + 32, 2)
                            rows[i] = tuple(r)

            return rows

    finally:
        conn.close()

# =========================
# 5) ALIGNMENT LOGIC (NEAREST MATCH WITH TOLERANCE)
# =========================
def _nearest_match(single_time: datetime, sorted_points: list, time_key: str, tolerance: timedelta):
    """
    Faster nearest match using binary search.
    sorted_points must be sorted ascending by time_key.
    Returns matched dict or None.
    """
    if not sorted_points or single_time is None:
        return None

    # Extract timestamps (skip nulls)
    times = []
    points = []
    for p in sorted_points:
        t = p.get(time_key)
        if t is not None:
            times.append(t)
            points.append(p)

    if not times:
        return None

    idx = bisect_left(times, single_time)

    candidates = []
    if idx < len(times):
        candidates.append((abs(times[idx] - single_time), points[idx]))
    if idx - 1 >= 0:
        candidates.append((abs(times[idx - 1] - single_time), points[idx - 1]))

    if not candidates:
        return None

    best_dt, best_point = min(candidates, key=lambda x: x[0])
    return best_point if best_dt <= tolerance else None

def fetch_simulated_feedback(zone="all", window="30m"):
    """
    Fetch simulated LLM agent feedback from simulated_occupant_feedback table.
    Returns list of dicts.
    """
    start_ts, end_ts = get_time_range(window)

    conn = get_db_connection()
    if not conn:
        return []

    try:
        with conn.cursor() as cur:
            if zone != "all":
                cur.execute(
                    """
                    SELECT agent_id,
                           agent_name,
                           zone,
                           comfort_level,
                           health_level,
                           emotion_level,
                           timestamp,
                           ieq_timestamp
                    FROM simulated_occupant_feedback
                    WHERE zone = %s
                      AND timestamp BETWEEN %s AND %s
                    ORDER BY timestamp ASC
                    """,
                    (zone, start_ts, end_ts)
                )
            else:
                cur.execute(
                    """
                    SELECT agent_id,
                           agent_name,
                           zone,
                           comfort_level,
                           health_level,
                           emotion_level,
                           timestamp,
                           ieq_timestamp
                    FROM simulated_occupant_feedback
                    WHERE timestamp BETWEEN %s AND %s
                    ORDER BY timestamp ASC
                    """,
                    (start_ts, end_ts)
                )

            rows = cur.fetchall()

            out = []
            for r in rows:
                # tuple-safe
                out.append({
                    "agent_id": r[0],              # e.g. "agent_01"
                    "agent_name": r[1],
                    "zone": r[2],
                    "comfort_level": r[3],
                    "health_level": r[4],
                    "emotion_level": r[5],
                    "timestamp": r[6],
                    "ieq_timestamp": r[7]
                })

            return out

    finally:
        conn.close()

def align_ieq_with_feedback(zone="all", window="30m", tolerance_minutes=5):
    tolerance = timedelta(minutes=tolerance_minutes)

    # IEQ rows are tuples
    ieq_rows = fetch_sensor_ieq(zone=zone, window=window)

    # Real feedback
    ch_rows = fetch_comfort_health_feedback(zone=zone, window=window)
    em_rows = fetch_emotion_feedback(zone=zone, window=window)

    # Simulated feedback
    sim_rows = fetch_simulated_feedback(zone=zone, window=window)

    # -----------------------------
    # Group REAL feedback by user
    # -----------------------------
    ch_by_user = defaultdict(list)
    for r in ch_rows:
        ch_by_user[r["user_id"]].append(r)

    em_by_user = defaultdict(list)
    for r in em_rows:
        em_by_user[r["user_id"]].append(r)

    for uid in ch_by_user:
        ch_by_user[uid].sort(key=lambda x: x["timestamp"])
    for uid in em_by_user:
        em_by_user[uid].sort(key=lambda x: x["timestamp"])

    # -----------------------------
    # Group SIMULATED feedback by IEQ timestamp
    # -----------------------------
    sim_by_ieq = defaultdict(list)
    for r in sim_rows:
        if r["ieq_timestamp"] is not None:
            sim_by_ieq[r["ieq_timestamp"]].append(r)

    # -----------------------------
    # Real user metadata
    # -----------------------------
    users = fetch_users(zone=zone)
    real_users = {}

    for u in users:
        if isinstance(u, dict):
            real_users[u["id"]] = u["username"]
        else:
            real_users[u[0]] = u[1]

    aligned = []

    # -----------------------------
    # Align per IEQ timestep
    # -----------------------------
    for ieq in ieq_rows:
        # ieq tuple:
        # (created_at, temp, humidity, voc, co2, pm2_5, pm1, pressure, radon_shc)
        t_ieq = ieq[0]

        row = {
            "created_at": t_ieq,
            "ieq": {
                "temp": ieq[1],
                "humidity": ieq[2],
                "voc": ieq[3],
                "co2": ieq[4],
                "pm2_5": ieq[5],
                "pm1": ieq[6],
                "pressure": ieq[7],
                "radon_shc": ieq[8]
            },
            "occupants": []
        }

        # ---------- REAL occupants ----------
        for uid, username in real_users.items():
            ch = _nearest_match(t_ieq, ch_by_user.get(uid, []), "timestamp", tolerance)
            em = _nearest_match(t_ieq, em_by_user.get(uid, []), "timestamp", tolerance)

            if ch or em:
                row["occupants"].append({
                    "actor_id": f"user_{uid}",
                    "name": username,                 # ← FIXED
                    "source": "real",
                    "comfort_level": ch["comfort_level"] if ch else None,
                    "health_level": ch["health_level"] if ch else None,
                    "emotion_level": em["emotion_level"] if em else None
                })

        # ---------- SIMULATED agents ----------
        for sim in sim_by_ieq.get(t_ieq, []):
            row["occupants"].append({
                "actor_id": sim["agent_id"],         # e.g. agent_01
                "name": sim["agent_name"],           # ← FIXED
                "source": "simulated",
                "comfort_level": sim["comfort_level"],
                "health_level": sim["health_level"],
                "emotion_level": sim["emotion_level"]
            })

        aligned.append(row)

    return aligned

# =========================
# ANALYTICAL ENGINE CORE
# =========================

def _safe_minutes_between(t1, t2):
    if not t1 or not t2:
        return None
    return (t2 - t1).total_seconds() / 60.0

# ---------- 1) Feedback Reliability ----------
def compute_feedback_reliability(zone="all", window="30m", stale_threshold_min=60):
    aligned = align_ieq_with_feedback(zone=zone, window=window, tolerance_minutes=5)

    if not aligned:
        return {
            "flag": "no_data",
            "per_actor": [],
            "global_coverage_ratio": 0.0,
            "real_coverage_ratio": 0.0,
            "sim_coverage_ratio": 0.0
        }

    # ---- collect all actors dynamically ----
    actor_ids = set()
    actor_meta = {}

    for step in aligned:
        for occ in step["occupants"]:
            aid = occ["actor_id"]
            actor_ids.add(aid)
            actor_meta[aid] = {
                "name": occ.get("name"),
                "source": occ.get("source")
            }

    # ---- initialize tracking ----
    cover_count = {aid: 0 for aid in actor_ids}
    last_fb_time = {aid: None for aid in actor_ids}

    # --- coverage by source ---
    real_steps_with_feedback = set()
    sim_steps_with_feedback = set()

    total_steps = len(aligned)
    latest_ieq_time = aligned[-1]["created_at"]

    # ---- traverse aligned timesteps ----
    for step in aligned:
        ts = step["created_at"]

        for occ in step["occupants"]:
            aid = occ["actor_id"]

            has_feedback = any([
                occ.get("comfort_level") is not None,
                occ.get("health_level") is not None,
                occ.get("emotion_level") is not None
            ])

            if has_feedback:
                cover_count[aid] += 1
                last_fb_time[aid] = ts

                if occ.get("source") == "real":
                    real_steps_with_feedback.add(ts)
                elif occ.get("source") == "simulated":
                    sim_steps_with_feedback.add(ts)

    # ---- per-actor results ----
    per_actor = []
    stale_count = 0

    for aid in actor_ids:
        lf = last_fb_time[aid]
        minutes_since = (
            (latest_ieq_time - lf).total_seconds() / 60.0
            if lf else None
        )

        stale = (minutes_since is None) or (minutes_since > stale_threshold_min)
        if stale:
            stale_count += 1

        per_actor.append({
            "actor_id": aid,
            "name": actor_meta[aid]["name"],
            "source": actor_meta[aid]["source"],
            "coverage_ratio": round(cover_count[aid] / total_steps, 3),
            "minutes_since_last_feedback": round(minutes_since, 2) if minutes_since else None,
            "stale": stale
        })

    # ---- global coverage ----
    steps_with_any_feedback = sum(
        1 for step in aligned
        if any(
            occ.get("comfort_level") is not None or
            occ.get("health_level") is not None or
            occ.get("emotion_level") is not None
            for occ in step["occupants"]
        )
    )

    global_coverage_ratio = (
        steps_with_any_feedback / total_steps
        if total_steps > 0 else 0.0
    )

    # ---- source-specific coverage ----
    real_coverage_ratio = (
        len(real_steps_with_feedback) / total_steps
        if total_steps > 0 else 0.0
    )

    sim_coverage_ratio = (
        len(sim_steps_with_feedback) / total_steps
        if total_steps > 0 else 0.0
    )

    # ---- summary flag ----
    if global_coverage_ratio >= 0.6 and stale_count == 0:
        flag = "good"
    elif global_coverage_ratio >= 0.3:
        flag = "moderate"
    else:
        flag = "poor"

    return {
        "flag": flag,
        "global_coverage_ratio": round(global_coverage_ratio, 3),
        "real_coverage_ratio": round(real_coverage_ratio, 3),
        "sim_coverage_ratio": round(sim_coverage_ratio, 3),
        "stale_actor_count": stale_count,
        "actor_count": len(actor_ids),
        "per_actor": per_actor
    }

# ---------- 2) Environmental Anomaly Detection ----------
def detect_seasonal_outliers(series, variable, period=576, alpha=3.5):
    """
    Seasonal Hybrid ESD (S-H-ESD) for a single variable.

    Parameters:
    - series: list of (timestamp, value)
    - variable: variable name (e.g., 'co2')
    - period: seasonal period (default = 24 for hourly daily cycle)
    - alpha: MAD z-score threshold (default 3.5)

    Returns:
    - list of anomaly events
    """

    events = []

    # Extract values and timestamps
    timestamps = [t for t, v in series if v is not None]
    values = np.array([v for t, v in series if v is not None])

    # Require at least one full seasonal cycle
    if len(values) < period:
        return events

    try:
        # STL decomposition
        stl = STL(values, period=period, robust=True)
        res = stl.fit()

        residuals = res.resid
        median = np.median(residuals)
        mad = np.median(np.abs(residuals - median))

        # Avoid division by zero
        if mad == 0:
            return events

        # Robust z-score
        z_scores = np.abs((residuals - median) / mad)

        for i, z in enumerate(z_scores):
            if z > alpha:
                events.append({
                    "timestamp": timestamps[i],
                    "type": "seasonal_outlier",
                    "variable": variable,
                    "value": values[i],
                    "residual": float(residuals[i]),
                    "z_score": float(z),
                    "method": "S-H-ESD"
                })

    except Exception as e:
        # Fail silently to avoid breaking anomaly pipeline
        print(f"[S-H-ESD] {variable} skipped: {e}")

    return events

def detect_environmental_anomalies(zone="all", window="30m",
                                   thresholds=None, roc_thresholds=None):
    """
    Environmental Anomaly Detection (Hybrid)

    Includes:
      1) Threshold violations (absolute)
      2) Rate-of-change anomalies (dynamic)
      3) Seasonal Hybrid ESD (statistical / contextual)

    SAFE for tuple-based IEQ rows.

    IEQ tuple format:
    (created_at, temp, humidity, voc, co2, pm2_5, pm1, pressure, radon_shc)
    """

    series = fetch_sensor_ieq(zone=zone, window=window)

    if thresholds is None:
        thresholds = {
            "voc": {"min": None, "max": 500},
            "co2": {"min": None, "max": 1000},
            "humidity": {"min": 20, "max": 60},
            "temp": {"min": 68, "max": 78},
            "pm2_5": {"min": None, "max": 35},
        }

    if roc_thresholds is None:
        roc_thresholds = {
            "voc": 75,
            "co2": 150,
            "humidity": 10,
            "temp": 2,
            "pm2_5": 12,
        }

    events = []
    if not series:
        return {"flag": "none", "events": events}

    # Map variable names to tuple indices
    idx = {
        "created_at": 0,
        "temp": 1,
        "humidity": 2,
        "voc": 3,
        "co2": 4,
        "pm2_5": 5,
        "pm1": 6,
        "pressure": 7,
        "radon_shc": 8,
    }

    # ======================================================
    # 1) Threshold Violations
    # ======================================================
    for row in series:
        t = row[idx["created_at"]]

        for var, lim in thresholds.items():
            i = idx[var]
            val = row[i]

            if val is None:
                continue

            vmin = lim.get("min")
            vmax = lim.get("max")

            if vmin is not None and val < vmin:
                events.append({
                    "timestamp": t,
                    "type": "threshold_violation",
                    "variable": var,
                    "value": val,
                    "bound": vmin,
                    "direction": "below_min",
                    "method": "rule"
                })

            if vmax is not None and val > vmax:
                events.append({
                    "timestamp": t,
                    "type": "threshold_violation",
                    "variable": var,
                    "value": val,
                    "bound": vmax,
                    "direction": "above_max",
                    "method": "rule"
                })

    # ======================================================
    # 2) Rate-of-Change Anomalies
    # ======================================================
    for i in range(1, len(series)):
        prev = series[i - 1]
        curr = series[i]

        t = curr[idx["created_at"]]

        for var, roc_thr in roc_thresholds.items():
            j = idx[var]
            v_prev = prev[j]
            v_curr = curr[j]

            if v_prev is None or v_curr is None:
                continue

            delta = v_curr - v_prev
            if abs(delta) >= roc_thr:
                events.append({
                    "timestamp": t,
                    "type": "rate_of_change",
                    "variable": var,
                    "delta": round(delta, 3),
                    "threshold": roc_thr,
                    "method": "roc"
                })

    # ======================================================
    # 3) Seasonal Hybrid ESD (S-H-ESD)
    # ======================================================
    # Build time series per variable
    variable_series = defaultdict(list)

    for row in series:
        t = row[idx["created_at"]]
        for var in idx:
            if var == "created_at":
                continue
            val = row[idx[var]]
            if val is not None:
                variable_series[var].append((t, val))

    # Apply S-H-ESD to ALL variables
    for var, ts in variable_series.items():
        shesd_events = detect_seasonal_outliers(
            ts,
            variable=var,
            period=24,    # daily seasonality
            alpha=3.5     # robust threshold
        )
        events.extend(shesd_events)

    # ======================================================
    # Final summary
    # ======================================================
    flag = "none" if len(events) == 0 else "detected"
    return {
        "flag": flag,
        "events": events
    }

# ---------- 3) Preference Likelihood Monitoring ----------
def fetch_preference_likelihood_series(zone="all", window="30m"):
    """
    Fetch preference likelihood time series from preference_predictions_v2.

    Returns:
      [{"timestamp": datetime, "preference_likelihood": float}, ...]
    sorted by timestamp ASC.
    """

    delta = parse_window(window)
    minutes = int(delta.total_seconds() / 60)

    conn = get_db_connection()
    if not conn:
        return []

    try:
        with conn.cursor() as cur:
            if zone != "all":
                cur.execute(
                    f"""
                    SELECT timestamp, preference_likelihood
                    FROM preference_predictions_v2
                    WHERE LOWER(zone) = LOWER(%s)
                      AND timestamp >= NOW() - INTERVAL {minutes} MINUTE
                    ORDER BY timestamp ASC
                    """,
                    (zone,)
                )
            else:
                cur.execute(
                    f"""
                    SELECT timestamp, preference_likelihood
                    FROM preference_predictions_v2
                    WHERE timestamp >= NOW() - INTERVAL {minutes} MINUTE
                    ORDER BY timestamp ASC
                    """
                )

            rows = cur.fetchall()

            return [
                {
                    "timestamp": r[0],
                    "preference_likelihood": float(r[1])
                }
                for r in rows
                if r[1] is not None
            ]

    except Exception as e:
        print("[fetch_preference_likelihood_series ERROR]", e)
        return []

    finally:
        conn.close()

def monitor_preference_likelihood(
    zone="all",
    window="30m",
    k=0.005,
    h=0.02,
    recent_n=10,
    prior_n=10
):
    """
    Preference trend monitoring using:
      - One-sided CUSUM (downward shift)
      - Sliding-window mean comparison

    Returns:
      {
        "flag": "stable" | "decline" | "insufficient_data" | "no_data",
        "series": [{"timestamp": ..., "preference_likelihood": ...}, ...]
      }
    """

    rows = fetch_preference_likelihood_series(zone=zone, window=window)

    if not rows:
        return {
            "flag": "no_data",
            "series": []
        }

    if len(rows) < 3:
        return {
            "flag": "insufficient_data",
            "series": rows
        }

    # ---- extract values ----
    values = [r["preference_likelihood"] for r in rows]
    series = [(r["timestamp"], r["preference_likelihood"]) for r in rows]

    # ---- baseline mean (early segment) ----
    base_vals = values[:max(3, len(values) // 3)]
    mu0 = sum(base_vals) / len(base_vals)

    # ---- CUSUM (downward) ----
    s_neg = 0.0
    cusum_triggered = False

    for _, x in series:
        s_neg = max(0.0, s_neg + (mu0 - x - k))
        if s_neg > h:
            cusum_triggered = True
            break

    # ---- sliding window comparison ----
    recent = values[-recent_n:]
    prior = (
        values[-(recent_n + prior_n):-recent_n]
        if len(values) >= (recent_n + prior_n)
        else []
    )

    delta = (
        (sum(recent) / len(recent)) - (sum(prior) / len(prior))
        if prior else None
    )

    sliding_triggered = (delta is not None and delta < 0)

    overall_flag = (
        "decline"
        if (cusum_triggered or sliding_triggered)
        else "stable"
    )

    return {
        "flag": overall_flag,
        "series": [
            {
                "timestamp": t,
                "preference_likelihood": v
            }
            for t, v in series
        ]
    }

# ---------- 4) Feedback Divergence ----------
def merge_feedback_events(events, tolerance_seconds=60):
    """
    Merge feedback events per actor within a time tolerance.

    Each event is a dict with:
      actor_id, name, source,
      comfort_level, health_level, emotion_level,
      timestamp
    """
    merged = []

    # Group by actor
    by_actor = defaultdict(list)
    for e in events:
        if e.get("timestamp") is not None:
            by_actor[e["actor_id"]].append(e)

    for actor_id, rows in by_actor.items():
        # Sort by timestamp
        rows.sort(key=lambda r: r["timestamp"])

        current = None
        for r in rows:
            if current is None:
                current = dict(r)
                continue

            dt = abs((r["timestamp"] - current["timestamp"]).total_seconds())

            if dt <= tolerance_seconds:
                # Merge fields if missing
                for key in ["comfort_level", "health_level", "emotion_level"]:
                    if current.get(key) is None and r.get(key) is not None:
                        current[key] = r[key]
            else:
                merged.append(current)
                current = dict(r)

        if current is not None:
            merged.append(current)

    # Sort final merged list globally by timestamp
    merged.sort(key=lambda r: r["timestamp"])
    return merged

def fetch_divergence_feedback(zone="all", hours=24):
    """
    Fetch REAL + SIMULATED feedback for divergence analysis
    over a fixed time horizon (default: last 24 hours).

    Output is actor-based and timestamped.
    """
    end_ts = datetime.now()
    start_ts = end_ts - timedelta(hours=hours)

    results = []

    conn = get_db_connection()
    if not conn:
        return results

    try:
        with conn.cursor() as cur:

            # ---------- REAL: comfort & health ----------
            if zone != "all":
                cur.execute(
                    """
                    SELECT chf.user_id, u.username, 'real' AS source,
                           chf.comfort_level, chf.health_level,
                           NULL AS emotion_level,
                           chf.timestamp
                    FROM comfort_health_feedback chf
                    JOIN newusers u ON u.id = chf.user_id
                    WHERE u.zone = %s
                      AND chf.timestamp BETWEEN %s AND %s
                    """,
                    (zone, start_ts, end_ts)
                )
            else:
                cur.execute(
                    """
                    SELECT chf.user_id, u.username, 'real' AS source,
                           chf.comfort_level, chf.health_level,
                           NULL AS emotion_level,
                           chf.timestamp
                    FROM comfort_health_feedback chf
                    JOIN newusers u ON u.id = chf.user_id
                    WHERE chf.timestamp BETWEEN %s AND %s
                    """,
                    (start_ts, end_ts)
                )

            for r in cur.fetchall():
                results.append({
                    "actor_id": f"user_{r[0]}",
                    "name": r[1],
                    "source": r[2],
                    "comfort_level": r[3],
                    "health_level": r[4],
                    "emotion_level": None,
                    "timestamp": r[6]
                })

            # ---------- REAL: emotion ----------
            if zone != "all":
                cur.execute(
                    """
                    SELECT mf.user_id, u.username, 'real' AS source,
                           NULL AS comfort_level,
                           NULL AS health_level,
                           mf.feedback,
                           mf.timestamp
                    FROM mental_feedback mf
                    JOIN newusers u ON u.id = mf.user_id
                    WHERE u.zone = %s
                      AND mf.timestamp BETWEEN %s AND %s
                    """,
                    (zone, start_ts, end_ts)
                )
            else:
                cur.execute(
                    """
                    SELECT mf.user_id, u.username, 'real' AS source,
                           NULL AS comfort_level,
                           NULL AS health_level,
                           mf.feedback,
                           mf.timestamp
                    FROM mental_feedback mf
                    JOIN newusers u ON u.id = mf.user_id
                    WHERE mf.timestamp BETWEEN %s AND %s
                    """,
                    (start_ts, end_ts)
                )

            for r in cur.fetchall():
                results.append({
                    "actor_id": f"user_{r[0]}",
                    "name": r[1],
                    "source": r[2],
                    "comfort_level": None,
                    "health_level": None,
                    "emotion_level": EMOTION_MAPPING.get(r[5]),
                    "timestamp": r[6]
                })

            # ---------- SIMULATED ----------
            if zone != "all":
                cur.execute(
                    """
                    SELECT agent_id, agent_name, 'simulated' AS source,
                           comfort_level, health_level, emotion_level,
                           timestamp
                    FROM simulated_occupant_feedback
                    WHERE zone = %s
                      AND timestamp BETWEEN %s AND %s
                    """,
                    (zone, start_ts, end_ts)
                )
            else:
                cur.execute(
                    """
                    SELECT agent_id, agent_name, 'simulated' AS source,
                           comfort_level, health_level, emotion_level,
                           timestamp
                    FROM simulated_occupant_feedback
                    WHERE timestamp BETWEEN %s AND %s
                    """,
                    (start_ts, end_ts)
                )

            for r in cur.fetchall():
                results.append({
                    "actor_id": r[0],
                    "name": r[1],
                    "source": r[2],
                    "comfort_level": r[3],
                    "health_level": r[4],
                    "emotion_level": r[5],
                    "timestamp": r[6]
                })

    finally:
        conn.close()

    #return results
    # Merge comfort/health/emotion within 1 minute per actor
    merged_results = merge_feedback_events(results, tolerance_seconds=180)
    return merged_results

def compute_divergence_block(records):
    """
    Compute alpha, MAD, counts, and label for a given list of records.
    Records must already be filtered to the desired group.

    valid_items = number of timestamps with >= 2 actors
                  (i.e., moments where divergence is computable)
    """

    if not records:
        return {
            "label": "no_data",
            "alpha": {"comfort": None, "health": None, "emotion": None},
            "mad": {"comfort": None, "health": None, "emotion": None},
            "actor_count": 0,
            "valid_items": 0
        }

    # -----------------------------
    # Group records by timestamp
    # -----------------------------
    by_time = defaultdict(list)
    for r in records:
        ts = r.get("timestamp")
        if ts is not None:
            by_time[ts].append(r)

    # -----------------------------
    # Count valid items (>= 2 actors)
    # -----------------------------
    valid_items = sum(
        1 for rows in by_time.values()
        if len(rows) >= 2
    )

    # -----------------------------
    # Build items for alpha
    # (all timestamps are included;
    #  alpha function will ignore rows with <2 ratings)
    # -----------------------------
    comfort_items, health_items, emotion_items = [], [], []

    for rows in by_time.values():
        comfort_items.append([r.get("comfort_level") for r in rows])
        health_items.append([r.get("health_level") for r in rows])
        emotion_items.append([r.get("emotion_level") for r in rows])

    alpha = {
        "comfort": krippendorff_alpha_ordinal(comfort_items),
        "health": krippendorff_alpha_ordinal(health_items),
        "emotion": krippendorff_alpha_ordinal(emotion_items)
    }

    # -----------------------------
    # MAD over all values in window
    # -----------------------------
    mad = {
        "comfort": pairwise_mad([r.get("comfort_level") for r in records]),
        "health": pairwise_mad([r.get("health_level") for r in records]),
        "emotion": pairwise_mad([r.get("emotion_level") for r in records])
    }

    # -----------------------------
    # Actor count (unique actors)
    # -----------------------------
    actor_count = len({r["actor_id"] for r in records})

    # -----------------------------
    # Label heuristic (unchanged)
    # -----------------------------
    valid_alphas = [v for v in alpha.values() if v is not None]
    avg_alpha = sum(valid_alphas) / len(valid_alphas) if valid_alphas else None

    if avg_alpha is None:
        label = "insufficient_data"
    elif avg_alpha >= 0.80:
        label = "agreement"
    elif avg_alpha >= 0.55:
        label = "mild"
    else:
        label = "strong"

    return {
        "label": label,
        "alpha": alpha,
        "mad": mad,
        "actor_count": actor_count,
        "valid_items": valid_items
    }

def compute_divergence_24h(zone="all", hours=24):
    """
    Computes separated divergence metrics over a fixed time horizon.

    Divergence modes:
      - combined    : real + simulated
      - real_only   : real vs real
      - sim_only    : simulated vs simulated
      - cross       : real vs simulated only (pairwise)
    """

    records = fetch_divergence_feedback(zone=zone, hours=hours)

    # Partition records
    real_records = [r for r in records if r.get("source") == "real"]
    sim_records  = [r for r in records if r.get("source") == "simulated"]

    # -------------------------------
    # Combined (current behavior)
    # -------------------------------
    combined = compute_divergence_block(records)

    # -------------------------------
    # Real-only
    # -------------------------------
    real_only = compute_divergence_block(real_records)

    # -------------------------------
    # Simulated-only
    # -------------------------------
    sim_only = compute_divergence_block(sim_records)

    # -------------------------------
    # Cross: real vs simulated
    # -------------------------------
    cross_pairs = []

    # Group by timestamp
    by_time = defaultdict(list)
    for r in records:
        by_time[r["timestamp"]].append(r)

    for rows in by_time.values():
        reals = [r for r in rows if r.get("source") == "real"]
        sims  = [r for r in rows if r.get("source") == "simulated"]

        for r in reals:
            for s in sims:
                cross_pairs.append({
                    "actor_id": f"{r['actor_id']}|{s['actor_id']}",
                    "comfort_level": (
                        abs(r["comfort_level"] - s["comfort_level"])
                        if r["comfort_level"] is not None and s["comfort_level"] is not None
                        else None
                    ),
                    "health_level": (
                        abs(r["health_level"] - s["health_level"])
                        if r["health_level"] is not None and s["health_level"] is not None
                        else None
                    ),
                    "emotion_level": (
                        abs(r["emotion_level"] - s["emotion_level"])
                        if r["emotion_level"] is not None and s["emotion_level"] is not None
                        else None
                    )
                })

    cross = {
        "label": "cross_group",
        "mad": {
            "comfort": pairwise_mad([p["comfort_level"] for p in cross_pairs]),
            "health": pairwise_mad([p["health_level"] for p in cross_pairs]),
            "emotion": pairwise_mad([p["emotion_level"] for p in cross_pairs])
        },
        "pair_count": len(cross_pairs)
    }

    return {
        "window_hours": hours,
        "records": json_safe(records),
        "divergence": {
            "combined": combined,
            "real_only": real_only,
            "sim_only": sim_only,
            "cross": cross
        }
    }

def _ordinal_distance(a, b, k_levels=5):
    # Normalized squared distance for ordinal scales
    if a is None or b is None:
        return None
    return ((a - b) / (k_levels - 1)) ** 2

def krippendorff_alpha_ordinal(items, k_levels=5):
    """
    Computes Krippendorff's alpha for ordinal data.
    items = list of lists, where each inner list is ratings for one "item" (e.g., one timestamp),
            with missing values allowed as None.
    """
    # Build category totals and coincidence counts
    # Categories are 1..k_levels
    cats = list(range(1, k_levels + 1))
    cat_index = {c: i for i, c in enumerate(cats)}

    # coincidence matrix O
    O = [[0.0 for _ in cats] for __ in cats]
    marg = [0.0 for _ in cats]

    total_ratings = 0

    for ratings in items:
        vals = [r for r in ratings if r is not None]
        n = len(vals)
        if n < 2:
            continue

        total_ratings += n
        # counts per category
        counts = [0 for _ in cats]
        for v in vals:
            if v in cat_index:
                counts[cat_index[v]] += 1

        # update marginals
        for i, c in enumerate(counts):
            marg[i] += c

        # update coincidence matrix using Krippendorff pair counting
        # o_ii += n_i (n_i - 1), o_ij += n_i * n_j for i != j
        for i in range(len(cats)):
            for j in range(len(cats)):
                if i == j:
                    O[i][j] += counts[i] * (counts[i] - 1)
                else:
                    O[i][j] += counts[i] * counts[j]

    # If no usable items
    M = sum(marg)
    if M < 2:
        return None

    # Observed disagreement Do
    # Do = sum_oij * delta_ij / sum_oij
    sumO = 0.0
    Do_num = 0.0
    for i, ci in enumerate(cats):
        for j, cj in enumerate(cats):
            oij = O[i][j]
            if oij <= 0:
                continue
            d = _ordinal_distance(ci, cj, k_levels=k_levels)
            sumO += oij
            Do_num += oij * d

    if sumO == 0:
        return None

    Do = Do_num / sumO

    # Expected disagreement De from marginals
    # De = sum_{i != j} m_i m_j delta_ij / (M*(M-1))
    denom = M * (M - 1)
    if denom <= 0:
        return None

    De_num = 0.0
    for i, ci in enumerate(cats):
        for j, cj in enumerate(cats):
            if i == j:
                continue
            De_num += marg[i] * marg[j] * _ordinal_distance(ci, cj, k_levels=k_levels)

    De = De_num / denom
    if De == 0:
        # Perfect agreement or no variability
        return 1.0

    alpha = 1.0 - (Do / De)
    return round(alpha, 4)

def pairwise_mad(values):
    vals = [v for v in values if v is not None]
    n = len(vals)
    if n < 2:
        return None
    total = 0.0
    cnt = 0
    for i in range(n):
        for j in range(i + 1, n):
            total += abs(vals[i] - vals[j])
            cnt += 1
    return round(total / cnt, 4) if cnt > 0 else None

def compute_feedback_divergence(zone="all", window="30m"):
    """
    Primary: Krippendorff's alpha (ordinal) across timestamps
    Secondary: Pairwise MAD on the latest available aligned timestamp
    Uses aligned data to create "items" = timestamps, "raters" = occupants.
    """
    aligned = align_ieq_with_feedback(zone=zone, window=window, tolerance_minutes=5)

    if not aligned:
        return {
            "label": "no_data",
            "alpha": {"comfort": None, "health": None, "emotion": None},
            "mad_latest": {"comfort": None, "health": None, "emotion": None}
        }

    # Items for alpha
    comfort_items = []
    health_items = []
    emotion_items = []

    for step in aligned:
        comfort_items.append([o.get("comfort_level") for o in step.get("occupants", [])])
        health_items.append([o.get("health_level") for o in step.get("occupants", [])])
        emotion_items.append([o.get("emotion_level") for o in step.get("occupants", [])])

    alpha_comfort = krippendorff_alpha_ordinal(comfort_items, k_levels=5)
    alpha_health = krippendorff_alpha_ordinal(health_items, k_levels=5)
    alpha_emotion = krippendorff_alpha_ordinal(emotion_items, k_levels=5)

    # MAD on latest timestamp
    latest = aligned[-1]
    occs = latest.get("occupants", [])
    mad_c = pairwise_mad([o.get("comfort_level") for o in occs])
    mad_h = pairwise_mad([o.get("health_level") for o in occs])
    mad_e = pairwise_mad([o.get("emotion_level") for o in occs])

    # Simple divergence label heuristic
    # Higher alpha = more agreement. MAD gives magnitude.
    # You can tune these later.
    alphas = [a for a in [alpha_comfort, alpha_health, alpha_emotion] if a is not None]
    avg_alpha = (sum(alphas) / len(alphas)) if alphas else None

    if avg_alpha is None:
        label = "insufficient_data"
    elif avg_alpha >= 0.80:
        label = "agreement"
    elif avg_alpha >= 0.55:
        label = "mild"
    else:
        label = "strong"

    return {
        "label": label,
        "alpha": {"comfort": alpha_comfort, "health": alpha_health, "emotion": alpha_emotion},
        "mad_latest": {"comfort": mad_c, "health": mad_h, "emotion": mad_e},
        "latest_timestamp": latest.get("created_at")
    }

# FEEDBACK ANOMALIES
FEEDBACK_ROC_THRESHOLDS = {
    "comfort_level": 2,
    "health_level": 2,
    "emotion_level": 2
}

def ieq_within_normal_bounds(ieq):
    """
    Checks whether IEQ values are within normal comfort/safety bands.
    """
    if not ieq:
        return False

    checks = [
        68 <= ieq.get("temp", 0) <= 78 if ieq.get("temp") is not None else False,
        20 <= ieq.get("humidity", 0) <= 60 if ieq.get("humidity") is not None else False,
        ieq.get("co2", 0) <= 1000 if ieq.get("co2") is not None else False,
        ieq.get("voc", 0) <= 400 if ieq.get("voc") is not None else False,
    ]

    return all(checks)

def detect_feedback_anomalies(zone="all", window="30m"):
    """
    Detects occupant feedback anomalies:
      1) Sudden feedback shifts (ROC)
      2) Intra-timestep disagreement (MAD)
      3) Human–Environment inconsistency (rule-based)

    Returns hybrid output:
      - per-actor events
      - aggregated summary
    """

    aligned = align_ieq_with_feedback(zone=zone, window=window, tolerance_minutes=5)

    if not aligned:
        return {
            "flag": "none",
            "summary": {},
            "events": []
        }

    events = []
    summary = defaultdict(int)

    # =====================================================
    # 1️⃣ Sudden Feedback Shift (Temporal ROC)
    # =====================================================
    per_actor_history = defaultdict(list)

    for step in aligned:
        ts = step["created_at"]
        for occ in step["occupants"]:
            per_actor_history[occ["actor_id"]].append({
                "timestamp": ts,
                "name": occ.get("name"),
                "source": occ.get("source"),
                "comfort_level": occ.get("comfort_level"),
                "health_level": occ.get("health_level"),
                "emotion_level": occ.get("emotion_level")
            })

    for actor_id, records in per_actor_history.items():
        records.sort(key=lambda r: r["timestamp"])

        for i in range(1, len(records)):
            prev = records[i - 1]
            curr = records[i]

            for dim, thr in FEEDBACK_ROC_THRESHOLDS.items():
                v_prev = prev.get(dim)
                v_curr = curr.get(dim)

                if v_prev is None or v_curr is None:
                    continue

                delta = v_curr - v_prev
                if abs(delta) >= thr:
                    events.append({
                        "timestamp": curr["timestamp"],
                        "type": "sudden_shift",
                        "dimension": dim.replace("_level", ""),
                        "actor_id": actor_id,
                        "name": curr["name"],
                        "source": curr["source"],
                        "value": v_curr,
                        "delta": delta,
                        "method": "roc"
                    })
                    summary["sudden_shift"] += 1

    # =====================================================
    # 2️⃣ Intra-Timestep Disagreement (MAD)
    # =====================================================
    for step in aligned:
        ts = step["created_at"]
        occupants = step["occupants"]

        for dim in ["comfort_level", "health_level", "emotion_level"]:
            real_vals = [o.get(dim) for o in occupants if o.get("source") == "real"]
            sim_vals  = [o.get(dim) for o in occupants if o.get("source") == "simulated"]

            def check_disagreement(values, label):
                mad = pairwise_mad(values)
                if mad is not None and mad >= 1.5:
                    events.append({
                        "timestamp": ts,
                        "type": "disagreement",
                        "dimension": dim.replace("_level", ""),
                        "group": label,
                        "mad": mad,
                        "method": "pairwise_mad"
                    })
                    summary["disagreement"] += 1

            check_disagreement(real_vals, "real_vs_real")
            check_disagreement(sim_vals, "simulated_vs_simulated")

            if real_vals and sim_vals:
                cross_vals = real_vals + sim_vals
                check_disagreement(cross_vals, "real_vs_simulated")

    # =====================================================
    # 3️⃣ Human–Environment Inconsistency
    # =====================================================
    for step in aligned:
        ts = step["created_at"]
        ieq = step.get("ieq", {})

        if not ieq_within_normal_bounds(ieq):
            continue

        for occ in step["occupants"]:
            discomfort = (
                (occ.get("comfort_level") is not None and occ["comfort_level"] <= 2) or
                (occ.get("emotion_level") is not None and occ["emotion_level"] <= 2)
            )

            if discomfort:
                events.append({
                    "timestamp": ts,
                    "type": "human_ieq_mismatch",
                    "dimension": "contextual",
                    "actor_id": occ["actor_id"],
                    "name": occ.get("name"),
                    "source": occ.get("source"),
                    "comfort_level": occ.get("comfort_level"),
                    "emotion_level": occ.get("emotion_level"),
                    "method": "rule_based"
                })
                summary["human_ieq_mismatch"] += 1

    flag = "detected" if events else "none"

    return {
        "flag": flag,
        "summary": dict(summary),
        "events": json_safe(events)
    }

@app.route("/login_page")
def login_page():
    return render_template("login.html")

@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login_page"))

@app.route("/authenticate", methods=["POST"])
def authenticate_user():
    username = request.form.get("username", "").replace(" ", "").strip().lower()

    conn = get_db_connection()
    if not conn:
        return render_template("login.html", error="Database connection failed.")

    try:
        with conn.cursor() as cur:
            cur.execute("SELECT id, username FROM newusers WHERE username = %s", (username,))
            user = cur.fetchone()

        if user:
            session["user_id"] = user["id"]
            session["username"] = user["username"]
            return redirect(url_for("analytics_engine_page"))
        return render_template("login.html", error="Invalid username.")
    finally:
        conn.close()

@app.route("/analytics-engine")
def analytics_engine_page():
    return render_template("analytics_engine.html")

@app.route("/api/raw/users")
def api_raw_users():
    zone = request.args.get("zone", "all")
    users = fetch_users(zone=zone)
    return jsonify({"zone": zone, "users": users})

@app.route("/api/raw/feedback")
def api_raw_feedback():
    zone = request.args.get("zone", "all")
    window = request.args.get("window", "30m")
    ch = fetch_comfort_health_feedback(zone=zone, window=window)
    em = fetch_emotion_feedback(zone=zone, window=window)
    return jsonify({
        "zone": zone,
        "window": window,
        "comfort_health": ch,
        "emotion": em
    })

@app.route("/api/raw/sensors")
def api_raw_sensors():
    zone = request.args.get("zone", "all")
    window = request.args.get("window", "30m")
    rows = fetch_sensor_ieq(zone=zone, window=window)
    latest = rows[-1] if rows else None

    payload = {
        "zone": zone,
        "window": window,
        "latest": latest,
        "series": rows
    }
    return jsonify(json_safe(payload))

@app.route("/api/raw/aligned")
def api_raw_aligned():
    zone = request.args.get("zone", "all")
    window = request.args.get("window", "30m")
    tol = request.args.get("tolerance_min", "5")

    try:
        tol = int(tol)
    except Exception:
        tol = 5

    aligned = align_ieq_with_feedback(zone=zone, window=window, tolerance_minutes=tol)
    return jsonify({
        "zone": zone,
        "window": window,
        "tolerance_min": tol,
        "aligned": aligned,
        "aligned_count": len(aligned)
    })

@app.route("/")
def root():
    # Simple redirect to analytics engine for this project
    return redirect(url_for("analytics_engine_page"))

@app.route("/api/analytics/divergence_24h")
def api_divergence_24h():
    zone = request.args.get("zone", "all")
    out = compute_divergence_24h(zone=zone, hours=24)
    return jsonify(json_safe(out))

@app.route("/api/analytics/reliability")
def api_analytics_reliability():
    zone = request.args.get("zone", "all")
    window = request.args.get("window", "30m")
    stale_thr = request.args.get("stale_threshold_min", "60")
    try:
        stale_thr = int(stale_thr)
    except Exception:
        stale_thr = 60

    out = compute_feedback_reliability(zone=zone, window=window, stale_threshold_min=stale_thr)
    return jsonify(out)

@app.route("/api/analytics/anomaly")
def api_analytics_anomaly():
    zone = request.args.get("zone", "all")
    window = request.args.get("window", "30m")
    out = detect_environmental_anomalies(zone=zone, window=window)
    return jsonify(out)

@app.route("/api/analytics/trend")
def api_analytics_trend():
    zone = request.args.get("zone", "all")
    window = request.args.get("window", "30m")
    out = monitor_preference_likelihood(zone=zone, window=window)
    return jsonify(json_safe(out))   # << KEY CHANGE

@app.route("/api/analytics/divergence")
def api_analytics_divergence():
    zone = request.args.get("zone", "all")
    window = request.args.get("window", "30m")
    out = compute_feedback_divergence(zone=zone, window=window)
    return jsonify(out)

@app.route("/api/analytics/summary")
def api_analytics_summary():
    zone = request.args.get("zone", "all")
    window = request.args.get("window", "30m")

    divergence = compute_feedback_divergence(zone=zone, window=window)
    reliability = compute_feedback_reliability(
        zone=zone,
        window=window,
        stale_threshold_min=60
    )
    env_anomaly = detect_environmental_anomalies(zone=zone, window=window)
    trend = monitor_preference_likelihood(zone=zone, window=window)

    # >>> NEW: feedback anomaly (SUMMARY ONLY)
    feedback_anomaly = detect_feedback_anomalies(zone=zone, window=window)

    payload = {
        "zone": zone,
        "window": window,

        # Existing
        "divergence": divergence,
        "reliability": reliability,
        "anomaly": env_anomaly,
        "trend": trend,

        # >>> NEW: human feedback anomaly (lightweight)
        "feedback_anomaly": {
            "flag": feedback_anomaly.get("flag"),
            "summary": feedback_anomaly.get("summary")
        },

        "generated_at": datetime.now()
    }

    return jsonify(json_safe(payload))

@app.route("/api/debug/db")
def debug_db():
    conn = get_db_connection()
    if not conn:
        return jsonify({"status": "fail", "error": "DB connection failed"})

    try:
        with conn.cursor() as cur:
            cur.execute("SHOW TABLES;")
            tables = cur.fetchall()
        return jsonify({"status": "ok", "tables": tables})
    finally:
        conn.close()

@app.route("/api/debug/preference_raw")
def debug_preference_raw():
    conn = get_db_connection()
    if not conn:
        return jsonify({"error": "DB connection failed"})

    try:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT id, timestamp, zone, preference_likelihood
                FROM preference_predictions_v2
                WHERE timestamp >= NOW() - INTERVAL 60 MINUTE
                ORDER BY timestamp DESC
                LIMIT 10
            """)
            rows = cur.fetchall()

        return jsonify({
            "row_count": len(rows),
            "rows": [
                {
                    "id": r[0],
                    "timestamp": r[1],
                    "zone": r[2],
                    "preference_likelihood": r[3]
                }
                for r in rows
            ]
        })
    finally:
        conn.close()

@app.route("/api/debug/routes")
def debug_routes():
    return jsonify(sorted([str(r) for r in app.url_map.iter_rules()]))

@app.route("/api/analytics/feedback_anomaly")
def api_analytics_feedback_anomaly():
    zone = request.args.get("zone", "all")
    window = request.args.get("window", "30m")

    out = detect_feedback_anomalies(zone=zone, window=window)

    return jsonify({
        "zone": zone,
        "window": window,
        **out
    })

@app.route("/api/analytics/feedback_anomaly_1h")
def api_analytics_feedback_anomaly_1h():
    zone = request.args.get("zone", "all")

    out = detect_feedback_anomalies(zone=zone, window="1h")

    return jsonify({
        "zone": zone,
        "window": "1h",
        **out
    })

@app.route("/api/analytics/feedback_anomaly_24h")
def api_analytics_feedback_anomaly_24h():
    zone = request.args.get("zone", "all")

    out = detect_feedback_anomalies(zone=zone, window="24h")

    return jsonify({
        "zone": zone,
        "window": "24h",
        **out
    })

@app.route("/api/analytics/divergence_1h")
def api_divergence_1h():
    zone = request.args.get("zone", "all")
    out = compute_divergence_24h(zone=zone, hours=1)
    return jsonify(json_safe(out))

if __name__ == "__main__":
    app.run(debug=True, host="0.0.0.0", port=5000)
