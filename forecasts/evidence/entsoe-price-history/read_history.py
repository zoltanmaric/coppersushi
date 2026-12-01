"""Read one DE–LU SDAC quarter-hour price curve's submission history."""

import argparse
import json
import os
import secrets
from datetime import UTC, date, datetime, time, timedelta
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo

import requests

PORTAL = "https://transparency.entsoe.eu/"
ISSUER = "https://keycloak.tp.entsoe.eu/realms/tp/protocol/openid-connect/"
ZONE = "10Y1001A1001A82H"


class SignInForm(HTMLParser):
    action: str | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        fields = dict(attrs)
        if tag == "form" and fields.get("id") == "kc-form-login":
            self.action = fields.get("action")


def portal_session(credentials: Path) -> requests.Session:
    """Sign in with the configured account and keep its portal token in memory."""
    session = requests.Session()
    response = session.get(PORTAL + "oidc/getClientId", params={"serviceName": "keycloak"}, timeout=20)
    response.raise_for_status()
    state = secrets.token_urlsafe()
    redirect = PORTAL + "oidc/callback"
    page = session.get(ISSUER + "auth", params={
        "client_id": response.json()["clientId"], "response_type": "token",
        "scope": "openid profile email", "redirect_uri": redirect, "state": state,
        "nonce": secrets.token_urlsafe(),
    }, timeout=20)
    form = SignInForm()
    form.feed(page.text)
    if not form.action or not form.action.startswith(ISSUER.rsplit("/protocol/", 1)[0] + "/login-actions/"):
        raise RuntimeError("The ENTSO-E sign-in form was unavailable")
    with credentials.open() as handle:
        info = os.fstat(handle.fileno())
        if info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise PermissionError("Use an owner-only account file")
        account = json.load(handle)
    reply = session.post(form.action, data={k: account[k] for k in ("username", "password")},
                         allow_redirects=False, timeout=20)
    location = urlsplit(reply.headers.get("Location", ""))
    fields = parse_qs(location.fragment)
    if location._replace(fragment="", query="").geturl() != redirect or fields.get("state") != [state]:
        raise RuntimeError(f"ENTSO-E sign-in did not complete (HTTP {reply.status_code})")
    if "access_token" not in fields:
        raise RuntimeError("ENTSO-E did not issue a portal access token")
    session.headers["Authorization"] = "Bearer " + fields["access_token"][0]
    return session


def history(credentials: Path, delivery_day: date) -> dict:
    """Return all listed revision metadata for the selected local delivery day."""
    def midnight(day: date) -> str:
        return datetime.combine(day, time(), ZoneInfo("Europe/Berlin")).astimezone(UTC).isoformat()

    with portal_session(credentials) as session:
        def read(operation: str, payload: dict) -> dict:
            response = session.post(PORTAL + operation, json=payload, timeout=20, allow_redirects=False)
            response.raise_for_status()
            return response.json()

        market = read("market/energyPrices/load", {
            "dateTimeRange": {"from": midnight(delivery_day), "to": midnight(delivery_day + timedelta(days=1))},
            "areaList": ["BZN|" + ZONE], "timeZone": "CET", "filterMap": {}, "sorterList": [],
            "intervalPageInfo": {"itemIndex": 0, "pageSize": 100},
        })
        series, = [item for item in market["instanceList"]
                   if item["businessDimensionMap"] == {"CONTRACT_TYPE": "A01", "OUT_AREA": ZONE,
                       "IN_AREA": "BZN|" + ZONE, "CLASSIFICATION_SEQUENCE": "1"}
                   and item["instanceAttributeMap"]["CURRENCY"] == "EUR"
                   and all(p["resolution"] == "PT15M" for p in item["curveData"]["periodList"])]
        result = read("storage/value/rich/history/load", {
            "instanceCode": series["storageInfo"]["instanceCode"], "metaDataCode": market["metaData"][0]["code"],
            "dataViewCode": market["dataViewCode"], "intervalPageInfo": {"itemIndex": 0, "pageSize": 100},
        })
        if "versionList" in result and len(result["versionList"]) != result["intervalPageInfo"]["total"]:
            raise ValueError("Incomplete history response")
        return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("credentials", type=Path)
    parser.add_argument("delivery_day", type=date.fromisoformat)
    args = parser.parse_args()
    print(json.dumps(history(args.credentials, args.delivery_day), indent=2))
