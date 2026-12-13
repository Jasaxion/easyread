"""Shared import completion; keep legacy uploads/URLs and background URLs equivalent."""
from ..library import citations
from ..translate import langs
from . import citation_import


def finish_import(app, ws, fresh, translate_after, scope=None, read=False, model="", target="", translation_extra="", citation=None, *, resume_processing=False, category="", interactive=False):
    fw = getattr(app, "folder_watch", None)
    added_cat = fw.apply_import_category(ws, category) if fw else False
    paper = ws.load("paper") or {}
    job = ws.load("job") or {}
    active = job.get("state") in ("queued", "running")
    reserve = resume_processing and active and job.get("type") == "prepare" and not job.get("translate")
    queued = reserve or ((fresh or resume_processing or not paper.get("meta", {}).get("pages")) and not active)
    if not queued and added_cat and translate_after and not read and fw and fw.maybe_translate_joined(ws, [category]):
        return {"id": ws.id, "new": fresh, "queued": True}
    translation = None
    if citation and translate_after:
        translation = citation_import.translation_state(paper, job)
        queued = translation == "queued"
    elif interactive and translate_after and not read and not active:
        queued = queued or bool((paper.get("translation") or {}).get("en_pages"))
    if queued:
        if translate_after and not read:
            langs.remember(ws, target)
        if paper.get("meta", {}).get("source_type") == "web":
            scope = "all"
        app.jobs.enqueue(ws, translate_after=translate_after, scope=scope, read=read, model=model, translation_extra=translation_extra)
    result = {"id": ws.id, "new": fresh, "queued": queued}
    if translation:
        result["translation"] = translation
    if citation:
        try:
            citations.link_reference(app.lib, citation[0], citation[1], citation[2], ws.id)
        except (ValueError, OSError) as error:
            result["citation_error"] = str(error)
    return result
