"""Local Flask factory. Housing decisions remain in the existing services."""

import sqlite3

from flask import Flask, abort, jsonify, request
from werkzeug.exceptions import HTTPException

from .config import FreshnessNotConfigured, configure
from .database.web import DatabaseUnavailable, close_db
from .routes.pages import pages
from .routes.api import api
from .routes.listings import listings


def create_app(config=None) -> Flask:
    app = Flask(__name__)
    configure(app, config)
    app.register_blueprint(pages)
    app.register_blueprint(api)
    app.register_blueprint(listings)
    app.teardown_appcontext(close_db)

    @app.before_request
    def limit_request_size():
        # Flask also bounds stream/form reads. Check declared sizes even on
        # foundation routes that have no reason to consume a request body.
        if request.content_length is not None and request.content_length > app.config["MAX_CONTENT_LENGTH"]:
            abort(413)

    @app.errorhandler(DatabaseUnavailable)
    def database_unavailable(error):
        messages = {
            "missing": "The housing database has not been configured at an existing location.",
            "inaccessible": "The housing database cannot currently be accessed.",
            "invalid": "The housing database is invalid or needs an explicit schema update.",
        }
        app.logger.warning("Housing database unavailable: %s", error.reason)
        return jsonify(error=f"database_{error.reason}", message=messages[error.reason]), 503

    @app.errorhandler(sqlite3.Error)
    def database_error(error):
        app.logger.exception("Housing database operation failed")
        return jsonify(error="database_error", message="Housing data is temporarily unavailable."), 503

    @app.errorhandler(FreshnessNotConfigured)
    def freshness_unavailable(error):
        return jsonify(error="freshness_not_configured",
                       message="Recommendations require an owner-configured review policy."), 503

    @app.errorhandler(HTTPException)
    def http_error(error):
        response = error.get_response()
        response.data = app.json.dumps({"error": error.name,
                                       "message": "Request too large." if error.code == 413
                                       else "The request could not be completed."})
        response.content_type = "application/json"
        return response

    @app.errorhandler(500)
    def internal_error(error):
        return jsonify(error="internal_error", message="The request could not be completed."), 500

    return app
