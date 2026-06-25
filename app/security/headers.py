"""Security response headers.

Centralises the security headers applied to every response. The Content
Security Policy is built from an explicit directive list so the policy is easy
to review and tighten. It can be rolled out in report-only mode first
(``CSP_REPORT_ONLY=true``) so violations are reported without breaking the
page during a soak period, and then enforced.
"""
from flask import current_app, request

# Explicit, locked-down Content Security Policy. The application serves no
# inline scripts and loads no third-party script/style origins, so every
# fetch directive is restricted to 'self'. 'unsafe-inline' and 'unsafe-eval'
# are deliberately omitted; object/frame embedding is disabled outright.
_CSP_DIRECTIVES = (
    ("default-src", "'self'"),
    ("script-src", "'self'"),
    ("style-src", "'self'"),
    ("img-src", "'self' data:"),
    ("font-src", "'self'"),
    ("connect-src", "'self'"),
    ("form-action", "'self'"),
    ("base-uri", "'self'"),
    ("object-src", "'none'"),
    ("frame-src", "'none'"),
    ("frame-ancestors", "'none'"),
)

# Switch off browser features the application never uses, so a successful
# injection cannot reach the camera, microphone, geolocation, etc.
_PERMISSIONS_POLICY = (
    "accelerometer=(), autoplay=(), camera=(), display-capture=(), "
    "encrypted-media=(), fullscreen=(self), geolocation=(), gyroscope=(), "
    "magnetometer=(), microphone=(), payment=(), usb=()"
)


def build_csp():
    """Assemble the CSP header value, appending report-uri when configured."""
    directives = list(_CSP_DIRECTIVES)
    report_uri = current_app.config.get("CSP_REPORT_URI") if current_app else None
    if report_uri:
        directives.append(("report-uri", report_uri))
    return "; ".join(f"{name} {value}" for name, value in directives)


def apply_security_headers(response):
    csp = build_csp()
    # During the prod soak period set CSP_REPORT_ONLY=true: violations are
    # reported but nothing is blocked. Flip it off to enforce.
    if current_app and current_app.config.get("CSP_REPORT_ONLY"):
        response.headers.setdefault("Content-Security-Policy-Report-Only", csp)
    else:
        response.headers.setdefault("Content-Security-Policy", csp)

    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Permissions-Policy", _PERMISSIONS_POLICY)

    if request.is_secure:
        response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")

    return response
