
import json
import os
import smtplib

from datetime import date, datetime, time
from email.message import EmailMessage
from pathlib import Path
from zoneinfo import ZoneInfo

import requests
from dotenv import load_dotenv


# ---------------------------------------------------------
# CONFIGURATION
# ---------------------------------------------------------

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

API_KEY = os.getenv("INTERNATIONAL_SHOWTIMES_API_KEY")

BASE_URL = "https://api.internationalshowtimes.com/v5"
TIMEZONE = ZoneInfo("Europe/Stockholm")

START_DATE = date.fromisoformat(
    os.getenv("MONITOR_START_DATE", "2026-12-16")
)
END_DATE = date.fromisoformat(
    os.getenv("MONITOR_END_DATE", "2026-12-16")
)

IDS_FILE = BASE_DIR / "filmstaden_ids.json"
STATE_FILE = BASE_DIR / "seen_showtimes.json"

# Email configuration
SMTP_HOST = os.getenv("SMTP_HOST", "smtp.gmail.com")
SMTP_PORT = int(os.getenv("SMTP_PORT", "587"))
SMTP_USERNAME = os.getenv("SMTP_USERNAME")
SMTP_PASSWORD = os.getenv("SMTP_APP_PASSWORD")

EMAIL_RECIPIENTS = [
    address.strip()
    for address in os.getenv("EMAIL_RECIPIENTS", "").split(",")
    if address.strip()
]


# ---------------------------------------------------------
# LOAD IDENTIFIERS AND PREVIOUSLY SEEN SHOWTIMES
# ---------------------------------------------------------

identifiers = json.loads(
    IDS_FILE.read_text(encoding="utf-8")
)

MOVIE_ID = str(
    identifiers["movie"]["international_showtimes_id"]
)

CINEMAS = identifiers["locations"]

if STATE_FILE.exists():
    state = json.loads(STATE_FILE.read_text(encoding="utf-8"))
else:
    state = {"seen_showtime_ids": []}

seen_ids = set(state["seen_showtime_ids"])


# ---------------------------------------------------------
# API REQUEST
# ---------------------------------------------------------

def get_showtimes(cinema_id, start, end):

    response = requests.get(
        f"{BASE_URL}/showtimes/",
        headers={"X-API-Key": API_KEY},
        params={
            "countries": "SE",
            "cinema_id": str(cinema_id),
            "movie_id": MOVIE_ID,
            "time_from": start.isoformat(),
            "time_to": end.isoformat(),
            "attribute_codes": "imax",
            "all_fields": "true"
        },
        timeout=30
    )

    response.raise_for_status()

    return response.json()["showtimes"]


# ---------------------------------------------------------
# FETCH CURRENT SHOWTIMES
# ---------------------------------------------------------

def fetch_showtimes():

    start = datetime.combine(
        START_DATE,
        time.min,
        tzinfo=TIMEZONE
    )

    end = datetime.combine(
        END_DATE,
        time.max,
        tzinfo=TIMEZONE
    )

    current = {}

    for city, location in CINEMAS.items():

        cinema = location["cinema"]

        showtimes = get_showtimes(
            cinema["id"],
            start,
            end
        )

        for showtime in showtimes:

            if "imax" not in showtime.get("attribute_codes", []):
                continue

            start_at = datetime.fromisoformat(
                showtime["start_at"]
            ).astimezone(TIMEZONE)

            if not START_DATE <= start_at.date() <= END_DATE:
                continue

            current[str(showtime["id"])] = {
                "city": city,
                "cinema": cinema["name"],
                "start_at": start_at.isoformat()
            }

        print(
            f"{city}: {len(showtimes)} screenings retrieved"
        )

    return current


# ---------------------------------------------------------
# FORMAT EMAIL
# ---------------------------------------------------------

def format_notification(showtimes):

    lines = [
        "New Dune: Part Three IMAX screenings have been published!",
        "",
        f"Monitoring period: {START_DATE} - {END_DATE}",
        ""
    ]

    for city in CINEMAS:

        city_screenings = [
            screening
            for screening in showtimes
            if screening["city"] == city
        ]

        if not city_screenings:
            continue

        cinema_name = CINEMAS[city]["cinema"]["name"]

        lines.append(f"{city} - {cinema_name}")

        grouped = {}

        for screening in city_screenings:

            start_at = datetime.fromisoformat(
                screening["start_at"]
            )

            grouped.setdefault(start_at.date(), []).append(
                start_at.strftime("%H:%M")
            )

        for screening_date in sorted(grouped):

            times = sorted(grouped[screening_date])

            lines.append(
                f"  {screening_date.strftime('%d %B %Y')}: "
                f"{', '.join(times)}"
            )

        lines.append("")

    lines.extend([
        f"Total new screenings: {len(showtimes)}",
        "",
        "Please check Filmstaden to make your booking."
    ])

    return "\n".join(lines)


# ---------------------------------------------------------
# SEND EMAIL
# ---------------------------------------------------------

def send_email(body):

    message = EmailMessage()

    message["Subject"] = (
        "New Dune: Part Three IMAX screenings published"
    )

    message["From"] = SMTP_USERNAME
    message["To"] = ", ".join(EMAIL_RECIPIENTS)

    message.set_content(body)

    with smtplib.SMTP(
        SMTP_HOST,
        SMTP_PORT,
        timeout=30
    ) as smtp:

        smtp.starttls()
        smtp.login(SMTP_USERNAME, SMTP_PASSWORD)

        smtp.send_message(
            message,
            to_addrs=EMAIL_RECIPIENTS
        )

    print(
        f"Email successfully sent to "
        f"{len(EMAIL_RECIPIENTS)} recipients."
    )


# ---------------------------------------------------------
# MAIN
# ---------------------------------------------------------

def main():

    print("\n" + "=" * 60)
    print("DUNE IMAX SCREENING MONITOR")
    print("=" * 60)

    print(f"Movie ID: {MOVIE_ID}")
    print(f"Monitoring: {START_DATE} - {END_DATE}")

    current = fetch_showtimes()

    new_showtimes = [
        screening
        for showtime_id, screening in current.items()
        if showtime_id not in seen_ids
    ]

    new_showtimes.sort(
        key=lambda screening: screening["start_at"]
    )

    print(f"\nTotal screenings: {len(current)}")
    print(f"New screenings: {len(new_showtimes)}")

    if not new_showtimes:

        print("\nNo new screenings. No notification sent.")
        return

    notification = format_notification(new_showtimes)

    print("\nNEW SCREENINGS:")
    print(notification)

    # Send one combined email
    send_email(notification)

    # Update state only after successful email delivery
    updated_ids = seen_ids | {
        showtime_id for showtime_id in current
    }

    STATE_FILE.write_text(
        json.dumps(
            {
                "seen_showtime_ids": sorted(updated_ids)
            },
            indent=4
        ),
        encoding="utf-8"
    )

    print("\nState file updated.")
    print("Monitoring completed successfully.")


if __name__ == "__main__":

    if not API_KEY:
        raise RuntimeError(
            "Missing INTERNATIONAL_SHOWTIMES_API_KEY."
        )

    if not SMTP_USERNAME or not SMTP_PASSWORD:
        raise RuntimeError("Missing SMTP credentials.")

    if not EMAIL_RECIPIENTS:
        raise RuntimeError("No email recipients configured.")

    if START_DATE > END_DATE:
        raise ValueError("Start date cannot be after end date.")

    main()
