FROM python:3.13-slim

WORKDIR /app

# 기본값은 가상 샘플 데이터. 원본이 없어도 실행된다.
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    W03_DATA_DIR=/app/sample/data \
    W03_POLICY_DIR=/app/sample/policy

# 패키지를 먼저 설치해 두면, 코드만 바뀔 때 이 단계는 캐시를 재사용한다.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY scripts ./scripts
COPY sample ./sample

# 관리자 권한 없이 실행하고, DB와 캐시를 쓸 폴더만 허용한다.
RUN useradd --create-home appuser \
    && mkdir -p /app/data \
    && chown -R appuser /app/data
USER appuser

EXPOSE 8000
CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]