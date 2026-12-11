"""원천 CSV 적재. 결함을 그대로 보존하기 위해 모든 열을 문자열로 읽는다."""
from __future__ import annotations

from pathlib import Path

import pandas as pd

from .config import DATA_DIR

RAW_FILES = {
    "orders": "orders_2026W46.csv",
    "sku": "sku_master.csv",
    "bins": "bins_inventory.csv",
    "locations": "locations.csv",
    "poc": "poc_grip_trials.csv",
    "poc_log": "poc_test_log.csv",
    "robot_faults": "event_robot_faults.csv",
    "arm_faults": "event_arm_faults.csv",
    "bagger_jams": "event_bagger_jams.csv",
    "g35": "growth_G35_replicas.csv",
    "check_travel": "check_travel_time.csv",
    "check_bag": "check_bag_fit.csv",
}


def read_raw(name: str, data_dir: Path = DATA_DIR) -> pd.DataFrame:
    """name은 RAW_FILES의 키 또는 파일명. BOM 유무와 상관없이 읽는다."""
    fname = RAW_FILES.get(name, name)
    return pd.read_csv(data_dir / fname, encoding="utf-8-sig", dtype=str, keep_default_na=False)


def load_all(data_dir: Path = DATA_DIR) -> dict[str, pd.DataFrame]:
    return {k: read_raw(k, data_dir) for k in RAW_FILES}
