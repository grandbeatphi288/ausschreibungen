"""Fehlende Zwischenzertifikate einzelner Hosts (Welle 63, 10.12.2026).

Manche Server senden beim TLS-Handshake nur ihr eigenes Zertifikat ohne das Zwischenzertifikat der ausstellenden CA. Browser
laden es über die AIA-Adresse nach, httpx/OpenSSL nicht – die Prüfung scheitert mit „unable to get local issuer certificate“.
Für solche Hosts geben wir das öffentliche Zwischenzertifikat der CA mit (``http.Abrufer``: eigener Transport nur für diesen
Host, certifi-Wurzeln plus dieses Zertifikat). Die Zertifikatsprüfung bleibt vollständig an: Die Kette muss weiter bei einer
Wurzel aus certifi enden, Hostname und Gültigkeit werden geprüft. Kein Zertifikat eines Servers, nur CA-Zwischenzertifikate.

Als Python-Text statt ``.pem``-Datei, weil ``.gitignore`` ``*.pem`` ausschließt (Schlüsseldateien); ein Zwischenzertifikat ist
öffentlich und kein Geheimnis.
"""

from __future__ import annotations

# SwissSign RSA TLS DV ICA 2022 - 1 (Aussteller: SwissSign RSA TLS Root CA 2022 - 1, in certifi), gültig bis 29.06.2036,
# SHA-256 B4:00:25:0E:F2:B0:9B:30:E9:AA:A3:E2:C2:00:17:B8:91:1B:D0:39:DF:8A:F5:49:49:C6:0A:ED:5B:F6:97:D4. Am 10.12.2026 von der
# AIA-Adresse des Laupheimer Blattzertifikats (http://aia.swisssign.ch/air-1b863385-f4a9-47fa-88a5-2a5abfd4a167) geladen; identisch
# mit dem Zwischenzertifikat, das www.laupheim.de selbst mitsendet.
SWISSSIGN_RSA_TLS_DV_ICA_2022_1 = """-----BEGIN CERTIFICATE-----
MIIGlDCCBHygAwIBAgIUdfhd2waw+oFYkeqDxcz85VeMGQ8wDQYJKoZIhvcNAQEL
BQAwUTELMAkGA1UEBhMCQ0gxFTATBgNVBAoTDFN3aXNzU2lnbiBBRzErMCkGA1UE
AxMiU3dpc3NTaWduIFJTQSBUTFMgUm9vdCBDQSAyMDIyIC0gMTAeFw0yMjA2Mjkw
OTI3NDZaFw0zNjA2MjkwOTI3NDZaMFAxCzAJBgNVBAYTAkNIMRUwEwYDVQQKEwxT
d2lzc1NpZ24gQUcxKjAoBgNVBAMTIVN3aXNzU2lnbiBSU0EgVExTIERWIElDQSAy
MDIyIC0gMTCCAiIwDQYJKoZIhvcNAQEBBQADggIPADCCAgoCggIBAKaewTKDmQFX
6+of4Wer3wvRdsofqoCXxvqGqOHJgORUn84QiI+O0YMpfix3xkC7G6aD9hR/ziqj
hSds4hcOKOhpCFoobvjsZHmL2HGsUAhu9eL9wNhew1/IuepLH0/Y/8i4nrkWrpYb
hxOXdMmfP7cCBz8t9ab/ciBl6O9F6SgrH/cF9hXI30Z0IoVJOV6EqF4PVQYuxPIQ
I0SGTRqYVAflmP6R3awJ1p4cUJiZx9OJ4aLobiM/5gVE+w/SQv9OJW0f9vMcNvsW
OVYlMDuYbyVxXHPnB90P+D3qfcVLketU/WvWWiw0FsTxlI6c5wGER4PTum0fqUmS
Or48cypLhUnoBkDbEgtQINGgfAhjZ1SjxTowlpFqjILy1IBxhiTMbUKcqKu1kPZc
CRjKE3qy/YoXE4c1ka8LSeDCNXxAqgmQA5aGcQ4yjrNcSmk8+47H6Dw4rX9xJKBY
ka0LA9macG70RsWGcxi63/UeS2iYYYE1iC+GC+K91TMlMyNAtvsE+Mp1jiqtTe8e
QdLJR4au3I5BEGXQf+rabKx03ZkaEjKM9Bpe+8MwabcTOfSm2kPiCVR9mbQj/4LL
2+bGbiF0Ak/9Yq1EsYxhyLYq/Xvqbf9w6UfgiZJ6xh75kcOgPZbh2+XyTTMJp/AV
VVgpFBPWto+jkOnRfPbHf5pA4r4erLc3AgMBAAGjggFjMIIBXzBcBggrBgEFBQcB
AQRQME4wTAYIKwYBBQUHMAKGQGh0dHA6Ly9haWEuc3dpc3NzaWduLmNoL2Fpci1h
ZWZmMzc0ZC0wZjdhLTRjNTUtYTAzNC0xNDQwMjkwY2ZhMzIwEgYDVR0TAQH/BAgw
BgEB/wIBADApBgNVHSAEIjAgMAgGBmeBDAECATAIBgYEAI96AQYwCgYIYIV0AVkC
AQEwUQYDVR0fBEowSDBGoESgQoZAaHR0cDovL2NybC5zd2lzc3NpZ24uY2gvY2Rw
LTk2NjFjMjlmLTkxMjEtNGY0Ni1hY2Q4LWVhZDRhMjJmNzE2MDAdBgNVHSUEFjAU
BggrBgEFBQcDAQYIKwYBBQUHAwIwDgYDVR0PAQH/BAQDAgEGMB0GA1UdDgQWBBTr
vX9Jk4zJ7uyiuvcc0mfwg7Hq3jAfBgNVHSMEGDAWgBRvjmKLk0Ow4UD2p8P98Q+4
DxU4pTANBgkqhkiG9w0BAQsFAAOCAgEAkPPSIbvwtGd0ms7TvfFf0CwxxeGrMIc2
uYqgY3XQf2rJzOtyWdgkgH1k+e8ySh7V6RHQVgGhsHo4W96+xMipIQkSM5Rz+7HC
XU1okj2gPIBq+bPNVVqReXFE9CJV2nSqBVAPYVNgyYxypOeneDVEuAmy+jegGVyi
65TIL9OSfiIOWjxOEuHVFbKelijxSmxGz0cPqLXu0C4ThEsy0pRy4sMRKvz7YjH2
24uT6/foEeiWY/7cb7plsQn46+YD9eQoIsSZQjPsrW0D3VRe4eoJ3WNLl+JEx6qv
Rkginq0r/NJDnKSrkX99npg/uA+lOK6xu2BWKNfXeYzQ2Pve6fEh0DHPn7VjHm7D
hx1iWYeWcbv6FiVNxsUHxVv8XGFsXOrYCwPM1d9523mTsdvlF0m53vJvVeAxkycZ
Ft4DNRbbDWJj3Bolxt6ugnQixiIY6UPVxbeV8injZI1CGa134s/swkiCdjPupjei
9vj5C7WX+kX8F9Tp0HPbjh2rDrsCFdOlfzhVpYTXA5m8Wh7ZFn7W6Y49mPHVFSP3
VXCDqTmjWIg0K3nVCqBWYWN583bsQ6IaXkJvm+peEoZL8kwavrRiYLPQnY7G4wDx
h1KhtHOgXPBh4hBwI6BqauK8WGBHnRvZ162FfDN3xHxmSIYKqfrysQ4MhPlp4bO3
JpsVa2mtZ50=
-----END CERTIFICATE-----
"""

# Host → Zwischenzertifikate (PEM), die der Server nicht mitsendet. ris.laupheim.de (SessionNet, 10.12.2026): nur das
# Blattzertifikat ``*.laupheim.de``; www.laupheim.de mit demselben Zertifikat sendet die Kette vollständig.
ZWISCHENZERTIFIKATE: dict[str, tuple[str, ...]] = {
    "ris.laupheim.de": (SWISSSIGN_RSA_TLS_DV_ICA_2022_1,),
}
