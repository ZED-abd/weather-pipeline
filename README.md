# Weather Data Ingestion — Bronze Layer

Python pipeline that pulls **current weather** from the [OpenWeatherMap](https://openweathermap.org/current) free API for Moroccan cities and lands the raw JSON (plus lightweight ingestion metadata) into **MinIO** (S3-compatible) or a **local `./bronze` mirror** when MinIO is offline.

This simulates a **data lake Bronze** landing zone: immutable, append-friendly JSON snapshots partitioned by `city` and `date`.

---

## 1. Prerequisites

- **Python 3.10+** recommended (uses modern type-hint syntax).
- **pip** for dependency installation.
- A **network connection** for OpenWeather and (optionally) MinIO.
- **bash** (Git Bash / WSL on Windows) if you want to use `scripts/download_minio.sh`.

---

## 2. Installation

```bash
cd weather-pipeline
python -m venv .venv

# Windows (cmd)
.venv\Scripts\activate

# macOS / Linux
source .venv/bin/activate

pip install -r requirements.txt
```

---

## 3. Download & start MinIO (no Docker)

### Download the binary

From the project root:

```bash
bash scripts/download_minio.sh
```

This auto-detects **Linux**, **macOS**, or **Windows (Git Bash/MSYS)** and downloads the official binary into the project directory (`./minio` or `./minio.exe`).

On **native Windows** without Bash, download manually from:

`https://dl.min.io/server/minio/release/windows-amd64/minio.exe`

and place it next to `main.py` (or update `MINIO_BIN` in `scripts/start_minio.bat`).

### Start the server

**Linux / macOS**

```bash
chmod +x scripts/start_minio.sh   # first time only
./scripts/start_minio.sh
```

**Windows**

```cmd
scripts\start_minio.bat
```

By default this uses a local folder `./minio-data` for object storage. The API listens on **`http://localhost:9000`** unless you override MinIO’s own environment variables.

Default root credentials (change for real deployments):

- Access key: `minioadmin`
- Secret key: `minioadmin`

---

## 4. OpenWeather free API key

1. Create an account at [OpenWeatherMap](https://home.openweathermap.org/users/sign_up).
2. Navigate to **API keys**: [https://openweathermap.org/api_keys](https://openweathermap.org/api_keys).
3. Generate a key and wait until it activates (can take up to a couple of hours for new accounts).

---

## 5. Configure `config/config.py` (or `.env`)

Edit `config/config.py` defaults **or** create a `.env` file beside `main.py`:

```env
OPENWEATHER_API_KEY=your_real_key_here
MINIO_ENDPOINT=http://localhost:9000
MINIO_ACCESS_KEY=minioadmin
MINIO_SECRET_KEY=minioadmin
MINIO_BUCKET=bronze
BRONZE_PATH=weather_raw
LOG_LEVEL=INFO
COLLECTION_INTERVAL_MINUTES=60
```

`python-dotenv` loads `.env` automatically on startup.

---

## 6. Running the pipeline (CLI)

All commands assume your working directory is `weather-pipeline/` **and** the virtual environment is active.

| Command | Purpose |
| --- | --- |
| `python main.py` | Same as `--run-once` (default). |
| `python main.py --run-once` | Fetch all cities once, upload JSON, print summary. |
| `python main.py --schedule` | Run ingestion every `COLLECTION_INTERVAL_MINUTES` until you press `Ctrl+C`. |
| `python main.py --list-files` | List objects under `weather_raw/` (MinIO or local mirror). |
| `python main.py --test-api` | Verify OpenWeather credentials with a sample call. |
| `python main.py --test-minio` | Verify MinIO connectivity / bucket readiness. |
| `python main.py --setup` | Create the bucket (if possible) and run readiness checks. |

---

## 7. Expected layout & JSON shape

### Object key layout (Bronze)

```
weather_raw/city=<City>/date=YYYY-MM-DD/data_<HH>h.json
```

Example:

```
bronze/weather_raw/city=Marrakech/date=2026-04-20/data_10h.json
```

(`bronze` is the **bucket name**; `weather_raw/...` is the **object key**.)

### JSON document

Each file contains:

```json
{
  "ingestion_metadata": {
    "ingested_at": "2026-04-20T10:00:00",
    "city_requested": "Marrakech",
    "api_source": "openweathermap.org",
    "pipeline_version": "1.0"
  },
  "raw_data": { "...original OpenWeather JSON..." }
}
```

### Local fallback mirror

If MinIO is down, files are written to:

```
./bronze/weather_raw/city=.../date=.../data_XXh.json
```

### Logs

Structured logs go to:

- **Console** (colored via `colorlog`)
- `logs/ingestion.log` (plain text)

Format:

```
[YYYY-MM-DD HH:MM:SS] [LEVEL] [module.name] message
```

---

## 8. Verify with MinIO Client (`mc`)

Install the [MinIO Client (`mc`)](https://min.io/docs/minio/linux/reference/minio-mc.html) and configure an alias:

```bash
mc alias set local http://localhost:9000 minioadmin minioadmin
mc ls local/bronze/weather_raw/
```

You should see partition folders such as `city=Marrakech/`.

---

## 9. Troubleshooting

| Symptom | Likely cause | What to do |
| --- | --- | --- |
| `401 Unauthorized` from OpenWeather | Invalid / inactive API key | Regenerate or wait for activation; confirm `.env` / `config.py`. |
| `404` for a city | Name not resolved with `,MA` suffix | Adjust `CITIES` in `config/config.py` (e.g. use `Casablanca` vs local spelling). |
| `429 Too Many Requests` | Free-tier rate limits | Increase `COLLECTION_INTERVAL_MINUTES` or reduce manual runs. |
| Connection errors to MinIO | Server not running / wrong port | Start MinIO (`scripts/start_minio.sh` or `.bat`), confirm `MINIO_ENDPOINT`. |
| Files appear only under `./bronze` | MinIO unreachable | Pipeline automatically falls back; logs include warnings. |
| `ModuleNotFoundError: config` | Wrong working directory | Always `cd weather-pipeline` before `python main.py`. |
| `boto3` SSL / proxy issues | Corporate network MITM | Configure system certificates / `AWS_CA_BUNDLE` as appropriate. |

---

## Project layout

```
weather-pipeline/
├── config/
│   └── config.py
├── src/
│   ├── api_client.py
│   ├── minio_client.py
│   ├── ingestion.py
│   └── scheduler.py
├── bronze/weather_raw/
├── logs/
├── scripts/
│   ├── start_minio.sh
│   ├── start_minio.bat
│   └── download_minio.sh
├── requirements.txt
├── main.py
└── README.md
```

---

## Notes

- **No Docker** is required; MinIO runs as a standalone binary.
- Paths use `pathlib.Path` internally for cross-platform compatibility.
- The API client retries **three** times with **exponential backoff** on transient network / 5xx / 429 responses.
