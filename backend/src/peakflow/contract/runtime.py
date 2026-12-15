"""Подключённые маршруты текущего API."""

from peakflow.contract.endpoints import ENDPOINTS

# Все маршруты каталога подключены; bootstrap сверяет их с группами обработчиков.
RUNTIME_ENDPOINTS = {endpoint.name for endpoint in ENDPOINTS}
