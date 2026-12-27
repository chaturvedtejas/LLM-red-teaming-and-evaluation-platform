pip install -e ".[dev]"
ruff check .
pytest
npm install --no-save playwright && npx playwright install chromium
node --test tests/e2e/ui.test.js
