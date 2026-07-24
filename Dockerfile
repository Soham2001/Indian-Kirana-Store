# Python 3.12 -- matplotlib 3.9.2 (and friends) ship prebuilt wheels for 3.12;
# 3.13/3.14 would try to build from source and fail.
FROM python:3.12-slim

WORKDIR /app

# Install deps first so this layer caches unless requirements.txt changes.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# The SQLite DB lives on a Fly volume mounted at /data (see fly.toml), pointed
# to by DATABASE_URL. seed.py is idempotent (skips rows that already exist), so
# running it on every boot creates the catalogue on the first, empty volume and
# is a harmless no-op on later restarts -- it never wipes existing bills/khata.
CMD ["sh", "-c", "python seed.py && python app.py"]
