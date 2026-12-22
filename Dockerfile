FROM python:3.12-slim
WORKDIR /app
ENV PROCURE_ROOT=/app PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
RUN useradd --create-home app && chown app /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY --chown=app . .
RUN pip install --no-cache-dir --no-deps .
USER app
# The image carries a built and tested warehouse, so it starts at once and a bad build never ships.
RUN python -m procure.pipeline
EXPOSE 8000 8501
CMD ["uvicorn", "procure.api:app", "--host", "0.0.0.0", "--port", "8000"]
