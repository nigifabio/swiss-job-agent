"""CVs that follow the profile: translations that line up with an edited profile, job CVs written again
when the profile changes (unless edited by hand), and Settings that tidy the list. No network."""
import json
import os
import time
from pathlib import Path

from fastapi.testclient import TestClient

from test_features import _job

PROFILE = {"name": "Dana Test", "headline": "Customer operations coordinator", "contact": {"email": "d@example.org", "location": "Lausanne"},
           "summary": "Customer operations coordinator with eight years in hotels and logistics in Switzerland.",
           "expertise": ["Customer service", "Planning", "Supplier coordination"],
           "experience": [{"title": "Front office lead", "org": "Hotel Lac", "loc": "Lausanne", "dates": "2019 – 2025",
                           "bullets": ["Led a team of six at the front desk.", "Handled guest complaints in four languages."]}],
           "education": ["Hotel school, 2012"]}
FR_JOB = {"title": "Coordinatrice service client", "company": "Acme SA", "location": "Lausanne",
          "description": "Nous cherchons une coordinatrice pour notre service client à Lausanne. Vous gérez les plannings, les fournisseurs "
                         "et les réclamations des clients avec notre équipe de six personnes."}


def _write(env, profile):
    Path(env.config.PROFILE_PATH).write_text(json.dumps(profile))
    later = time.time() + 5                                           # "edited after": a later modification time
    os.utime(env.config.PROFILE_PATH, (later, later))


def _translate(env, c):
    form = {"headline": "Coordinatrice des opérations clients", "summary": "Coordinatrice des opérations clients avec huit ans d'expérience.",
            "expertise_0": "Service client", "expertise_1": "Planification", "expertise_2": "Coordination des fournisseurs",
            "exp_0_title": "Responsable de la réception", "exp_0_b_0": "Direction d'une équipe de six personnes à la réception.",
            "exp_0_b_1": "Traitement des réclamations en quatre langues.", "education_0": "École hôtelière, 2012"}
    r = c.post("/profile/translate/fr", data=form, follow_redirects=False)
    assert r.status_code == 303
    return json.loads(Path(env.tailor.translated_path("fr")).read_text())


def test_a_translation_follows_the_profile_after_edits(env):
    Path(env.config.PROFILE_PATH).write_text(json.dumps(PROFILE))
    c = TestClient(env.web.app)
    tr = _translate(env, c)
    assert tr["_source"]["exp_0_b_1"] == "Handled guest complaints in four languages."          # the originals are kept
    job = {"id": 1, **FR_JOB}
    cv, lang = env.tailor.localized(PROFILE, job)
    assert lang == "fr" and cv["headline"] == "Coordinatrice des opérations clients" and cv["name"] == "Dana Test"
    assert env.strength.translation_state(PROFILE, "fr")["todo"] == [] and not env.strength.stale(env.strength.translation_state(PROFILE, "fr"))
    # the person edits the profile: one point reworded, one skill added, the two points swapped
    edited = json.loads(json.dumps(PROFILE))
    edited["experience"][0]["bullets"] = ["Handled guest complaints in four languages.", "Led a team of seven at the front desk."]
    edited["expertise"] = ["Excel"] + edited["expertise"]
    _write(env, edited)
    cv, lang = env.tailor.localized(edited, job)
    assert lang == "fr"                                                                         # still used, although the shape changed
    assert cv["experience"][0]["bullets"] == ["Traitement des réclamations en quatre langues.", "Led a team of seven at the front desk."]
    assert cv["expertise"] == ["Excel", "Service client", "Planification", "Coordination des fournisseurs"]
    st = env.strength.translation_state(edited, "fr")
    assert st["usable"] and sorted(st["todo"]) == ["exp_0_b_1", "expertise_0"] and env.strength.stale(st)
    page = c.get("/profile/translate/fr").text
    assert page.count("new or changed</span>") == 2 and "2 text(s) are new or changed since your last translation" in page
    assert "Traitement des réclamations en quatre langues." in page                             # moved text keeps its translation in the form
    assert "⚠ to update" in c.get("/cv").text
    jid = _job(env, FR_JOB["title"], description=FR_JOB["description"])
    detail = c.get(f"/job/{jid}").text
    assert "2 text(s) of your profile are new or changed and not translated into FR yet" in detail and 'href="/profile/translate/fr"' in detail
    _translate(env, c)                                                                          # translating them again clears it
    c.post("/profile/translate/fr", data={"expertise_0": "Excel", "exp_0_b_1": "Direction d'une équipe de sept personnes."})
    assert env.strength.translation_state(edited, "fr")["todo"] == []


def test_an_older_translation_without_originals(env):
    profile = json.loads(json.dumps(PROFILE))
    Path(env.config.PROFILE_PATH).write_text(json.dumps(profile))
    old = {k: profile[k] for k in ("headline", "summary", "expertise", "experience", "education")}
    old["headline"] = "Coordinatrice"
    Path(env.tailor.translated_path("fr")).write_text(json.dumps(old))
    os.utime(env.tailor.translated_path("fr"), (time.time() - 100, time.time() - 100))
    _write(env, profile)
    st = env.strength.translation_state(profile, "fr")
    assert st["usable"] and st["unknown"] and st["todo"] == []                                   # same shape: lined up item by item
    assert env.tailor.localized(profile, {"id": 1, **FR_JOB})[0]["headline"] == "Coordinatrice"
    shorter = dict(profile, expertise=profile["expertise"][:1])
    _write(env, shorter)
    st = env.strength.translation_state(shorter, "fr")
    assert st["usable"] is False and env.tailor.localized(shorter, {"id": 1, **FR_JOB})[1] == "en"   # can't line up: own language
    c = TestClient(env.web.app)
    assert "changed a lot since this version was saved" in c.get("/profile/translate/fr").text


def test_job_cvs_follow_the_profile_unless_edited_by_hand(env):
    Path(env.config.PROFILE_PATH).write_text(json.dumps(PROFILE))
    c = TestClient(env.web.app)
    a = _job(env, "Operations coordinator", description="Customer service and planning.")
    b = _job(env, "Customer service lead", description="Planning and suppliers.")
    legacy = _job(env, "Front desk coordinator", description="Hotel.")
    c.post(f"/job/{a}/cv")
    c.post(f"/job/{b}/cv")
    env.store.update_fields(legacy, {"cv_text": "## PROFILE\nOld text.\n"})                      # written before this existed
    hand = env.store.get_job(b)["cv_text"].replace("Hotel Lac", "Hotel Lac (Lausanne)")
    c.post(f"/job/{b}/cv/save", data={"text": hand})
    assert "Kept up to date" in c.get(f"/job/{a}").text and "written before CVs followed your profile" in c.get(f"/job/{legacy}").text
    env.tailor.refresh_job_cvs()                                                                # settle the starting point
    # the person edits the profile through the site: the page that saves it triggers the update
    edited = json.loads(json.dumps(PROFILE))
    edited["summary"] = "Customer operations coordinator with nine years in hotels, logistics and events in Switzerland."
    _write(env, edited)
    form = {k: (",".join(map(str, v)) if isinstance(v, list) else str(int(v) if isinstance(v, (bool, float)) else v))
            for k, v in ((k, getattr(env.config, k)) for k in env.config.EDITABLE)}
    c.post("/settings", data=form)                                                              # any page that can change a CV's inputs
    ja, jb = env.store.get_job(a), env.store.get_job(b)
    assert "nine years" in ja["cv_text"] and ja["cv_auto"] == env.tailor.text_hash(ja["cv_text"])
    assert "nine years" not in jb["cv_text"] and "Hotel Lac (Lausanne)" in jb["cv_text"]       # edited by hand: kept
    assert env.store.get_job(legacy)["cv_text"] == "## PROFILE\nOld text.\n"
    from pypdf import PdfReader
    assert "nine years" in " ".join(p.extract_text() for p in PdfReader(env.tailor.cv_path(a)).pages)
    assert "edited this CV by hand, so it was not rewritten" in c.get(f"/job/{b}").text
    assert env.tailor.refresh_job_cvs() == 0                                                    # nothing changed since: nothing to do
    c.post(f"/job/{b}/cv")                                                                      # "Rewrite the CV": follows the profile again
    assert "nine years" in env.store.get_job(b)["cv_text"] and "Kept up to date" in c.get(f"/job/{b}").text


def test_saving_settings_moves_jobs_they_would_not_find(env):
    c = TestClient(env.web.app)
    keep = _job(env, "Cloud Architect")
    gone = _job(env, "DevOps Engineer")
    chosen = _job(env, "DevOps Lead", "shortlisted")
    form = {k: (",".join(map(str, v)) if isinstance(v, list) else str(int(v) if isinstance(v, (bool, float)) else v))
            for k, v in ((k, getattr(env.config, k)) for k in env.config.EDITABLE)}
    form["TITLE_KEYWORDS"] = "architect"
    r = c.post("/settings", data=form, follow_redirects=False)
    assert "removed=1" in r.headers["location"]
    assert "1 job(s) in “new” that these settings would not find were moved to Discarded" in c.get(r.headers["location"]).text
    assert env.store.get_job(gone)["status"] == "discarded" and env.store.get_job(gone)["discard_reason"] == "filtered"
    assert env.store.get_job(keep)["status"] == "new" and env.store.get_job(chosen)["status"] == "shortlisted"
    form["UI_LANG"] = "fr"                                                                      # nothing searched changed: nothing moves
    assert "removed" not in c.post("/settings", data=form, follow_redirects=False).headers["location"]
    assert "2 offre(s) dans « nouvelles » que ces réglages ne trouveraient pas ont été déplacées dans Écartées" in c.get("/settings?saved=1&removed=2").text
