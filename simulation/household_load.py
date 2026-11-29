
# read h25 data Werte pro Monat × Tagestyp × Uhrzeit
# Für jede Stunde in deinem bestehenden Preis-/Wetter-Zeitraum: Monat + Tagestyp bestimmen (drei Kategorien, nicht nur Wochentag/Wochenende: WT, SA, FT — FT enthält auch Feiertage, nicht nur Sonntage — deine Vereinfachung von vorhin entscheiden: Feiertage ignorieren oder holidays-Paket nutzen)
# Die 4 Viertelstundenwerte für diese Stunde aus der Tabelle holen
#  Dynamisierungsfunktion anwenden um Stundenwert zu ermitteln

import pandas as pd
import datetime
import holidays
from dataclasses import dataclass
from zoneinfo import ZoneInfo

BERLIN_HOLIDAYS = holidays.country_holidays("DE", subdiv="BE")
H25_NORMALIZATION = 1000000     # H25 is normalised to 1 million kWh/year


@dataclass
class HouseholdLoadReading:
    timestamp_utc: datetime.datetime
    load_kwh: float

# reads and modifies the household load profile header
# one row equals a 15 min slot, 96 rows in total, 4h to 4h+3 gives hour h
# 36 columns, 12 months x 3 day types


def load_H25_profile(filepath: str) -> pd.DataFrame:
    raw_data = pd.read_excel(filepath, sheet_name='H25', header=None)

    months_li = [x.month for x in raw_data.loc[2, 2:]]
    days_li = list(raw_data.loc[3, 2:])

    # building column labels
    midx = pd.MultiIndex.from_arrays([months_li, days_li])

    profile = raw_data.loc[4:, 2:]
    profile.columns = midx
    profile = profile.reset_index(drop=True).astype(float)

    return profile

# Returns the BDEW day type (WT/SA/FT) for a Berlin local time. Sundays and public holidays count as FT.


def get_day_type(local_time: datetime.datetime) -> str:

    weekday = local_time.weekday()
    if local_time in BERLIN_HOLIDAYS or weekday == 6:
        return 'FT'
    if weekday == 5:
        return 'SA'
    return 'WT'


def get_price_timestamps(conn) -> list[datetime.datetime]:
    # query only for timestamp_utc which have weather and price data

    with conn.cursor() as cur:
        cur.execute('SELECT e.timestamp_utc FROM energy_prices AS e'
                    ' INNER JOIN raw_radiation AS r ON r.timestamp_utc = e.timestamp_utc'
                    ' ORDER BY e.timestamp_utc')
        data = cur.fetchall()

    timestamps = [item[0] for item in data]
    return timestamps


def apply_dynamization(x0: float, t: int):

    return x0 * (-3.92e-10 * t**4 + 3.20e-7 * t**3 -
                 7.02e-5 * t**2 + 2.10e-3 * t + 1.24)


# take timestamps, get which day is weekday, weekend and holiday
# do i need to convert timezones? yes from utc to local time
# lookup the right value for timestamp from profile dataframe and call the apply_dynamization function using that

def get_household_load(timestamps: list[datetime.datetime], profile: pd.DataFrame, annual_consumption_kwh: float) -> list[HouseholdLoadReading]:

    results = []
    scale_factor = annual_consumption_kwh / H25_NORMALIZATION

    for ts in timestamps:
        if ts.tzinfo is None:
            raise ValueError(f"timestamp must be timezone-aware: {ts}")

        timestamp_local = ts.astimezone(ZoneInfo("Europe/Berlin"))
        month = timestamp_local.month
        day_type = get_day_type(timestamp_local)
        hour = timestamp_local.hour

        daily_profile = profile[month, day_type]

        hourly_consumption_kwh = 0
        day_of_year = timestamp_local.timetuple().tm_yday

        for i in range(4):
            quarterhour_value = apply_dynamization(
                daily_profile[4*hour+i], day_of_year) * scale_factor
            hourly_consumption_kwh += quarterhour_value

        results.append(HouseholdLoadReading(timestamp_utc=ts, load_kwh=hourly_consumption_kwh))
        print(sum(r.load_kwh for r in results))
    return results
