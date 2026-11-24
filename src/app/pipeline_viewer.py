"""Task-independent reference UI for synthesis and evolution.

Only the curated pipeline model is served. This module does not enumerate task
folders, import generation runtimes, or execute environment and reward code.
"""
from flask import Blueprint, render_template

pipeline_bp = Blueprint(
    "pipeline", __name__, template_folder="templates",
    static_folder="static", static_url_path="/assets",
)


@pipeline_bp.get("/")
def pipeline_page():
    return render_template("pipeline_viewer.html")


@pipeline_bp.get("/api/pipeline")
def pipeline_model():
    return pipeline_bp.send_static_file("pipeline_agent_guide.json")
