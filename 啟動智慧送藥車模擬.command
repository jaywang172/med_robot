#!/usr/bin/env bash
# macOS Finder 雙擊一鍵啟動整套智慧送藥車模擬系統（Gazebo + Nav2 + 護理站前端）
cd "$(dirname "$0")"
exec bash sim/scripts/start_all.sh "$@"
