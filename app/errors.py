from flask import jsonify, request, render_template


def register_error_handlers(app):
    for status_code in (400, 401, 403, 404, 500):
        app.register_error_handler(status_code, _error_response)


def _error_response(error):
    status_code = getattr(error, "code", 500)
    message = getattr(error, "description", "Internal server error")

    if request.accept_mimetypes.best == "application/json" or request.path.startswith("/api/"):
        return jsonify(error=message, status_code=status_code), status_code

    return render_template("error.html", status_code=status_code, message=message), status_code
