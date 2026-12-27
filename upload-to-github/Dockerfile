FROM python:3.13-slim
WORKDIR /app
COPY pyproject.toml README.md LICENSE ./
COPY src ./src
RUN pip install --no-cache-dir ".[claude]" && useradd --create-home app
USER app
EXPOSE 8321
CMD ["holdfast", "serve", "--host", "0.0.0.0", "--no-browser"]
