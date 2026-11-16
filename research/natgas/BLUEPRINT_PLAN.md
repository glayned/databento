# Окружение для glayned/natgas_bot

У репозитория нет blueprint, поэтому в новой сессии `pytest` не установлен.

Предлагаю минимальный blueprint:

- `maintenance`: `pip install -r requirements.txt` (requests и pytest);
- `knowledge.test`: `python3 -m pytest tests/ -q`.

Обе команды я выполнил в этой сессии: 34 теста проходят. Линтера в репозитории нет.
