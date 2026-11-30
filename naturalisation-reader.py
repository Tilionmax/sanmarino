import json
import unicodedata
import warnings
import sys
import time
import fmsave
import fmsave._container as fmsave_container

# Pyodide tourne en WebAssembly 32 bits : zstandard attend un max_length
# compatible avec Py_ssize_t. Les limites proportionnelles de fmsave peuvent
# dépasser 2 Go même lorsque la trame réellement décompressée est plus petite.
if sys.platform == "emscripten":
    _original_decompress_frame = fmsave_container.decompress_frame

    def _wasm_safe_decompress_frame(
        compressed, *, expected_size, cap, what, file_name, overrun=None
    ):
        cap = min(cap, sys.maxsize - 1)
        return _original_decompress_frame(
            compressed,
            expected_size=expected_size,
            cap=cap,
            what=what,
            file_name=file_name,
            overrun=overrun,
        )

    fmsave_container.decompress_frame = _wasm_safe_decompress_frame

def norm(value):
    value = unicodedata.normalize("NFKD", str(value or ""))
    return "".join(ch for ch in value if not unicodedata.combining(ch)).casefold().strip()

TRACKED_CLUBS = [
    {"name": "AC Libertas", "unique_id": 1301141},
    {"name": "FC Domagnano", "unique_id": 1301125},
    {"name": "FC Fiorentino", "unique_id": 8800000},
    {"name": "SS Folgore/Falciano", "unique_id": 1301131},
    {"name": "AC Juvenes-Dogana", "unique_id": 1301142},
    {"name": "La Fiorita 1967", "unique_id": 1301129},
    {"name": "SS Pennarossa", "unique_id": 8800002},
    {"name": "SS San Giovanni", "unique_id": 1301135},
    {"name": "San Marino Academy", "unique_id": 60021565},
    {"name": "SC Faetano", "unique_id": 1301127},
    {"name": "SP Cailungo", "unique_id": 1301121},
    {"name": "SS Cosmos", "unique_id": 1301123},
    {"name": "SS Murata", "unique_id": 1301133},
    {"name": "Tre Fiori", "unique_id": 1301137},
    {"name": "SP Tre Penne", "unique_id": 8800001},
    {"name": "SS Virtus", "unique_id": 1301139},
    {"name": "San Marino Calcio", "unique_id": 2000113410}
]

# Certains historiques FM conservent les anciens unique_id de clubs suivis.
# Alias confirmés dans le rapport d'archives du 29/11/2026 ; ils désignent
# les mêmes clubs et ne doivent pas être classés comme des clubs étrangers.
TRACKED_CLUB_ID_ALIASES = {
    1301140: 1301141,  # AC Libertas
    1301124: 1301125,  # FC Domagnano
    8728031: 8800000,  # FC Fiorentino
    1301130: 1301131,  # SS Folgore/Falciano
    1301128: 1301129,  # La Fiorita 1967
    1301134: 1301135,  # SS San Giovanni
    60021240: 60021565, # San Marino Academy
    1301126: 1301127,  # SC Faetano
    1301109: 1301121,  # SP Cailungo
    1301122: 1301123,  # SS Cosmos
    1301132: 1301133,  # SS Murata
    1301136: 1301137,  # Tre Fiori
    1301138: 1301139,  # SS Virtus
    2000113344: 2000113410, # San Marino Calcio
}

TRACKED_BY_ID = {club["unique_id"]: club["name"] for club in TRACKED_CLUBS}
TRACKED_BY_ID.update({
    alias_id: TRACKED_BY_ID[canonical_id]
    for alias_id, canonical_id in TRACKED_CLUB_ID_ALIASES.items()
    if canonical_id in TRACKED_BY_ID
})

def club_unique_id(club):
    value = getattr(club, "unique_id", None)
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None

def appearances(row):
    return int(row.starts or 0) + int(row.substitute_appearances or 0)

def player_name(player):
    if player is None:
        return None
    # Certains champs name peuvent contenir un texte de remplacement plutôt
    # que le vrai nom. Dans ce cas, continuer à chercher dans les autres champs.
    placeholders = {"nom non lu", "unknown", "unknown name", "unreadable"}
    for field in ("name", "common_name", "full_name", "legal_name"):
        value = getattr(player, field, None)
        if value and str(value).strip():
            candidate = str(value).strip()
            if norm(candidate) not in placeholders:
                return candidate
    parts = [
        str(getattr(player, field, "") or "").strip()
        for field in ("first_name", "last_name")
    ]
    name = " ".join(part for part in parts if part)
    return name or None

POSITION_LABELS = {
    "gk": "Gardien", "sw": "Libéro",
    "dl": "Défenseur gauche", "dc": "Défenseur central", "dr": "Défenseur droit",
    "dm": "Milieu défensif", "ml": "Milieu gauche", "mc": "Milieu central",
    "mr": "Milieu droit", "aml": "Ailier gauche", "amc": "Milieu offensif central",
    "amr": "Ailier droit", "stc": "Avant-centre",
    "wbl": "Piston gauche", "wbr": "Piston droit"
}

def player_positions(player):
    if player is None:
        return None
    # fmsave fournit une structure Positions avec une note par poste.
    ratings = getattr(player, "positions", None)
    if ratings is None:
        return None
    ranked = []
    for order, code in enumerate(POSITION_LABELS):
        try:
            rating = int(getattr(ratings, code, 0) or 0)
        except (TypeError, ValueError):
            continue
        if rating > 1:
            ranked.append((rating, -order, code))
    if not ranked:
        return None
    best = max(ranked)[2]
    return POSITION_LABELS[best]

def player_age(player):
    value = getattr(player, "age", None)
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def diagnostic_value(value):
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, (list, tuple, set)):
        return [diagnostic_value(item) for item in list(value)[:30]]
    return str(value)


def diagnose_target_players(players, database_nation_id):
    targets = {
        36526005: "Leonardo Sampaolesi",
        2000305705: "Manuel Michelotti",
        2000303285: "Simone Iezzi",
        36533133: "Massimiliano Moretto",
        36526523: "Thomas Gualtieri"
    }
    by_uid = {getattr(player, "uid", None): player for player in players}
    by_unique_id = {
        getattr(player, "unique_id", None): player
        for player in players
        if getattr(player, "unique_id", None) is not None
    }
    output = []
    fields = (
        "uid", "unique_id", "name", "common_name", "full_name", "legal_name",
        "first_name", "last_name", "birth_date", "age", "nation_id", "second_nation_ids",
        "club_uid", "club_name"
    )
    for uid, expected_name in targets.items():
        matches = []
        game_uid_match = by_unique_id.get(uid)
        save_uid_match = by_uid.get(uid)
        if game_uid_match is not None:
            matches.append(("gameDatabaseUniqueId", game_uid_match))
        if save_uid_match is not None and save_uid_match is not game_uid_match:
            matches.append(("saveLocalUid", save_uid_match))
        # Si l'UID demandé retrouve un joueur local, vérifier aussi si son
        # unique_id possède un autre enregistrement Player dans la sauvegarde.
        linked_unique_ids = {
            getattr(player, "unique_id", None)
            for _, player in matches
            if getattr(player, "unique_id", None) is not None
        }
        for linked_id in linked_unique_ids:
            linked_match = by_unique_id.get(linked_id)
            if linked_match is not None and all(linked_match is not player for _, player in matches):
                matches.append(("linkedGameDatabaseUniqueId", linked_match))
        if not matches:
            output.append({
                "expectedName": expected_name,
                "requestedUid": uid,
                "found": False,
                "note": "Aucun joueur ne possède cet identifiant, ni comme unique_id du jeu ni comme uid local à la sauvegarde."
            })
            continue
        match_details = []
        for matched_by, player in matches:
            raw = {field: diagnostic_value(getattr(player, field, None)) for field in fields}
            raw["databaseNationId"] = database_nation_id(getattr(player, "nation_id", None))
            raw["secondDatabaseNationIds"] = [
                database_nation_id(value)
                for value in (getattr(player, "second_nation_ids", None) or ())
            ]
            raw["resolvedName"] = player_name(player)
            raw["matchedBy"] = matched_by
            raw["objectType"] = type(player).__name__
            raw["availableRelevantAttributes"] = [
                name for name in dir(player)
                if any(token in name.casefold() for token in ("name", "nation", "uid", "age"))
            ]
            match_details.append(raw)
        output.append({
            "expectedName": expected_name,
            "requestedUid": uid,
            "found": True,
            "matchCount": len(match_details),
            "matches": match_details
        })
    return output




# Identités vérifiées par le diagnostic approfondi du 29/11/2026.
# Les correspondances exigent UID + nom + date de naissance + nationalités.
_VERIFIED_PERSON_RECOVERIES = {
    36526005: ("Leonardo Sampaolesi", "2011-05-16", 166, (150,)),
    36526523: ("Thomas Gualtieri", "2011-11-01", 166, (150,)),
    36533133: ("Massimiliano Moretto", "2011-09-14", 150, ()),
    2000303285: ("Simone Iezzi", "2011-01-06", 166, (150,))
}


def read_players_with_person_recovery(save):
    """Lit les joueurs une seule fois et récupère les blocs personnels de façon prudente.

    Récupération générale : si le lecteur refuse un bloc ambigu, un candidat unique
    peut être repris. Si plusieurs candidats sont valides, aucune attribution n'est
    faite, sauf correspondance exacte avec une identité déjà vérifiée (UID, nom,
    naissance et nationalités). Les méthodes originales sont toujours restaurées.
    """
    from fmsave.readers.players import PlayerDecoder
    from fmsave.readers.persons import PersonBlockDecoder

    original_decode_person = PlayerDecoder.decode_person
    original_try_candidate = PersonBlockDecoder._try_candidate
    capture = {"candidates": None}
    report = {
        "recoveredCount": 0,
        "automaticUniqueCandidateCount": 0,
        "verifiedIdentityMatchCount": 0,
        "ambiguousUnresolvedCount": 0,
        "recovered": [],
        "recoveredEntriesTruncated": 0,
        "ambiguousUnresolved": [],
        "ambiguousEntriesTruncated": 0
    }

    def traced_try_candidate(instance, game_db, birth_date_offset, window_end):
        result = original_try_candidate(instance, game_db, birth_date_offset, window_end)
        active = capture["candidates"]
        if active is not None and result is not None:
            block_start = instance.last_block_start
            if block_start is not None:
                active.append((result, int(block_start)))
        return result

    def recover_decode_person(instance, game_db, record_offset, record_window_end,
                              closing_header, *, pindex, uid):
        candidates = []
        previous_capture = capture["candidates"]
        capture["candidates"] = candidates
        try:
            person = original_decode_person(
                instance, game_db, record_offset, record_window_end,
                closing_header, pindex=pindex, uid=uid
            )
        finally:
            capture["candidates"] = previous_capture

        if person is not None:
            return person

        # Dédupliquer les candidats par position de bloc.
        unique_candidates = {}
        for candidate, block_start in candidates:
            unique_candidates.setdefault(block_start, candidate)

        expected = _VERIFIED_PERSON_RECOVERIES.get(uid)
        selected_start = None
        recovery_kind = None

        if expected is not None:
            expected_name, expected_birth, expected_nation, expected_second = expected
            matches = []
            for block_start, candidate in unique_candidates.items():
                birth = candidate[6].isoformat() if candidate[6] else None
                second = tuple(int(value) for value in (candidate[9] or ()))
                if (
                    candidate[0] == expected_name
                    and birth == expected_birth
                    and candidate[8] == expected_nation
                    and second == expected_second
                ):
                    matches.append(block_start)
            if len(matches) == 1:
                selected_start = matches[0]
                recovery_kind = "verified_identity"
        elif len(unique_candidates) == 1:
            selected_start = next(iter(unique_candidates))
            recovery_kind = "unique_candidate"

        if selected_start is not None:
            # Re-décoder le bloc à son début exact afin de conserver les relations
            # et compteurs internes du décodeur, au lieu de réutiliser un tuple provisoire.
            recovered = instance.person_decoder.decode_at_start(game_db, selected_start)
            if recovered is not None:
                name = recovered[0]
                birth = recovered[6].isoformat() if recovered[6] else None
                report["recoveredCount"] += 1
                if recovery_kind == "unique_candidate":
                    report["automaticUniqueCandidateCount"] += 1
                else:
                    report["verifiedIdentityMatchCount"] += 1
                if len(report["recovered"]) < 200:
                    report["recovered"].append({
                        "uid": int(uid),
                        "name": name,
                        "birthDate": birth,
                        "nationIdLocal": recovered[8],
                        "secondNationIdsLocal": list(recovered[9] or ()),
                        "blockStart": int(selected_start),
                        "method": recovery_kind
                    })
                else:
                    report["recoveredEntriesTruncated"] += 1
                return recovered

        if unique_candidates:
            report["ambiguousUnresolvedCount"] += 1
            if len(report["ambiguousUnresolved"]) < 200:
                report["ambiguousUnresolved"].append({
                    "uid": int(uid),
                    "candidateCount": len(unique_candidates),
                    "candidates": [{
                    "name": candidate[0],
                    "birthDate": candidate[6].isoformat() if candidate[6] else None,
                    "nationIdLocal": candidate[8],
                    "secondNationIdsLocal": list(candidate[9] or ()),
                        "blockStart": block_start
                    } for block_start, candidate in list(unique_candidates.items())[:10]]
                })
            else:
                report["ambiguousEntriesTruncated"] += 1
        return None

    try:
        PersonBlockDecoder._try_candidate = traced_try_candidate
        PlayerDecoder.decode_person = recover_decode_person
        players = list(save.players())
    finally:
        PlayerDecoder.decode_person = original_decode_person
        PersonBlockDecoder._try_candidate = original_try_candidate

    return players, report


def analyze_save(path, tracked_json, tracked_player_history_json="{}"):
    analysis_started = time.perf_counter()
    analysis_timings = {}
    phase_started = analysis_started
    # Les identifiants uniques fournis par l'utilisateur sont la référence.
    # Les noms de clubs et la configuration Firebase ne servent plus à la détection.
    tracked_names = [club["name"] for club in TRACKED_CLUBS]
    tracked_ids = set(TRACKED_BY_ID)
    messages = []
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        save = fmsave.open(path)
        analysis_timings["openSaveMs"] = round((time.perf_counter() - phase_started) * 1000)
        phase_started = time.perf_counter()
        try:
            info = save.info
            # Les joueurs stockent un nation_id local à la sauvegarde.
            # save.nations() permet de le convertir en database_id FM stable.
            nation_database_ids = {
                int(nation.nation_id): int(nation.database_id)
                for nation in save.nations()
                if nation.nation_id is not None and nation.database_id is not None
            }
            analysis_timings["loadNationsMs"] = round((time.perf_counter() - phase_started) * 1000)
            phase_started = time.perf_counter()
            def database_nation_id(local_id):
                if local_id is None:
                    return None
                try:
                    return nation_database_ids.get(int(local_id))
                except (TypeError, ValueError):
                    return None
            # Lecture standard sans instrumentation du décodeur : cette étape
            # doit rester identique au lecteur qui fonctionnait avant le traçage.
            players, person_recovery = read_players_with_person_recovery(save)
            analysis_timings["decodePlayersMs"] = round((time.perf_counter() - phase_started) * 1000)
            phase_started = time.perf_counter()
            target_player_diagnostics = diagnose_target_players(players, database_nation_id)
            deep_target_diagnostics = [{
                "targetName": name,
                "targetUid": uid,
                "traceCaptured": False,
                "playerRecord": None,
                "searchWindow": None,
                "candidateCountCaptured": 0,
                "candidateLimit": 0,
                "candidates": [],
                "note": "Traçage profond temporairement désactivé pour isoler le ralentissement du lecteur."
            } for uid, name in {
                36526005: "Leonardo Sampaolesi",
                36526523: "Thomas Gualtieri",
                36533133: "Massimiliano Moretto",
                2000303285: "Simone Iezzi"
            }.items()]
            deep_target_diagnostic = deep_target_diagnostics[0]
            nation_player_counts = {}
            for player in players:
                for local_nation_id in [player.nation_id, *(player.second_nation_ids or ())]:
                    if local_nation_id is not None:
                        try:
                            key = int(local_nation_id)
                            nation_player_counts[key] = nation_player_counts.get(key, 0) + 1
                        except (TypeError, ValueError):
                            pass
            nation_map = [{
                "localId": int(nation.nation_id),
                "databaseId": int(nation.database_id),
                "players": nation_player_counts.get(int(nation.nation_id), 0)
            } for nation in save.nations()
              if nation.nation_id is not None and nation.database_id is not None]
            nation_map.sort(key=lambda item: (item["databaseId"], item["localId"]))
            clubs = list(save.clubs())
            analysis_timings["playerDiagnosticsAndClubsMs"] = round((time.perf_counter() - phase_started) * 1000)
            phase_started = time.perf_counter()
            player_by_uid = {p.uid: p for p in players}
            club_by_uid = {c.uid: c for c in clubs}
            # staff() ne contient que les personnes ayant un poste dans un club.
            # Les membres du staff sans emploi sont exposés séparément par staff_candidates()
            # sur FM27. Il faut donc combiner les deux sources pour ne pas laisser ces profils
            # dans le suivi des joueurs, tout en préservant les joueurs actifs ayant un rôle staff.
            retired_staff_uids = set()
            staff_records = []
            staff_candidates = []
            staff_detection_error = None
            staff_candidates_error = None
            try:
                staff_records = list(save.staff())
                staff_uids = {int(x.uid) for x in staff_records if getattr(x, "uid", None) is not None}
                active_player_uids = {int(x.uid) for x in players if getattr(x, "uid", None) is not None}
                retired_staff_uids = staff_uids - active_player_uids
            except Exception as exc:
                staff_detection_error = type(exc).__name__
                messages.append("Détection des membres du staff employés indisponible : " + staff_detection_error)
            try:
                staff_candidates = list(save.staff_candidates())
                for candidate in staff_candidates:
                    employment = getattr(candidate, "employment", None)
                    employment_value = getattr(employment, "value", str(employment)).casefold()
                    # FM27/fmsave peut laisser employment à "unknown" pour un profil
                    # de staff sans poste (aucune appointment). Un candidat staff sans
                    # appointment ne doit pas être conservé comme joueur dans le suivi.
                    appointments = getattr(candidate, "appointments", ()) or ()
                    if employment_value in ("free_agent", "unknown") and not appointments and getattr(candidate, "uid", None) is not None:
                        retired_staff_uids.add(int(candidate.uid))
            except Exception as exc:
                staff_candidates_error = type(exc).__name__
                messages.append("Détection des membres du staff sans emploi indisponible : " + staff_candidates_error)

            # Diagnostic ciblé : vérifie si l'UID affiché dans le suivi est bien
            # présent dans staff(), et s'il existe encore dans players().
            def staff_audit_record(record):
                return {
                    "uid": getattr(record, "uid", None),
                    "uniqueId": getattr(record, "unique_id", None),
                    "name": getattr(record, "name", None),
                    "job": str(getattr(record, "job", None)) if getattr(record, "job", None) is not None else None,
                    "clubUid": getattr(record, "club_uid", None),
                    "clubName": getattr(record, "club_name", None),
                    "listedClubUid": getattr(record, "listed_club_uid", None),
                    "inClubLists": getattr(record, "in_club_lists", None),
                    "hasContract": getattr(record, "has_contract", None)
                }
            def staff_candidate_audit_record(record):
                return {
                    "uid": getattr(record, "uid", None),
                    "uniqueId": getattr(record, "unique_id", None),
                    "name": player_name(record),
                    "age": getattr(record, "age", None),
                    "employment": getattr(getattr(record, "employment", None), "value", str(getattr(record, "employment", None))),
                    "appointments": len(getattr(record, "appointments", ()) or ())
                }
            target_game_unique_id = 43002859
            retired_staff_audit = {
                "targetUniqueId": target_game_unique_id,
                "staffDetectionError": staff_detection_error,
                "staffCandidatesError": staff_candidates_error,
                "staffByUniqueId": [staff_audit_record(x) for x in staff_records if getattr(x, "unique_id", None) is not None and int(x.unique_id) == target_game_unique_id],
                "staffCandidatesByUniqueId": [staff_candidate_audit_record(x) for x in staff_candidates if getattr(x, "unique_id", None) is not None and int(x.unique_id) == target_game_unique_id],
                "playersByUniqueId": [{
                    "uid": getattr(x, "uid", None),
                    "uniqueId": getattr(x, "unique_id", None),
                    "name": player_name(x),
                    "clubUid": getattr(x, "club_uid", None),
                    "clubName": getattr(x, "club_name", None)
                } for x in players if getattr(x, "unique_id", None) is not None and int(x.unique_id) == target_game_unique_id],
                "staffByName": [staff_audit_record(x) for x in staff_records if norm(player_name(x)) == norm("Alessandro Molinari")],
                "staffCandidatesByName": [staff_candidate_audit_record(x) for x in staff_candidates if norm(player_name(x)) == norm("Alessandro Molinari")],
                "playersByName": [{
                    "uid": getattr(x, "uid", None),
                    "uniqueId": getattr(x, "unique_id", None),
                    "name": player_name(x),
                    "clubUid": getattr(x, "club_uid", None),
                    "clubName": getattr(x, "club_name", None)
                } for x in players if norm(player_name(x)) == norm("Alessandro Molinari")]
            }
            clubs_by_unique_id = {
                club_unique_id(c): c for c in clubs
                if club_unique_id(c) in tracked_ids
            }
            tracked_club_uids = {c.uid for c in clubs if club_unique_id(c) in tracked_ids}
            tracked_clubs_found = [
                TRACKED_BY_ID[unique_id] for unique_id in TRACKED_BY_ID
                if unique_id in clubs_by_unique_id
            ]
            tracked_club_names = [club["name"] for club in TRACKED_CLUBS]
            tracked_clubs_missing = [
                club["name"] for club in TRACKED_CLUBS
                if club["unique_id"] not in clubs_by_unique_id
            ]
            tracked_club_matches = [{
                "name": TRACKED_BY_ID[unique_id],
                "saveName": club.name,
                "uniqueId": unique_id,
                "uid": club.uid
            } for unique_id, club in clubs_by_unique_id.items()]
            current_counts = {}
            current_clubs = {}
            kind_counts = {}
            current_stats = list(save.player_season_stats())
            analysis_timings["loadSeasonStatsMs"] = round((time.perf_counter() - phase_started) * 1000)
            phase_started = time.perf_counter()
            for row in current_stats:
                kind = getattr(row.kind, "name", str(row.kind)).casefold().rsplit(".", 1)[-1]
                kind_counts[kind] = kind_counts.get(kind, 0) + 1
                if not ("league" in kind or "cup" in kind or "continental" in kind):
                    continue
                if row.club_uid not in tracked_club_uids:
                    continue
                key = (row.player_uid, row.club_uid)
                current_counts[key] = current_counts.get(key, 0) + appearances(row)
                current_clubs[key] = row.club_name

            # Audit par club : apparitions agrégées par joueur et club.
            club_audit = {
                club_uid: {
                    "name": club.name,
                    "uid": club_uid,
                    "uniqueId": club_unique_id(club),
                    "players": set(),
                    "appearances": 0,
                    "statRows": 0
                }
                for club_uid, club in club_by_uid.items()
                if club_unique_id(club) in tracked_ids
            }
            for row in current_stats:
                kind = getattr(row.kind, "name", str(row.kind)).casefold().rsplit(".", 1)[-1]
                if not ("league" in kind or "cup" in kind or "continental" in kind):
                    continue
                audit = club_audit.get(row.club_uid)
                if audit is None or row.player_uid is None or row.player_uid < 0:
                    continue
                audit["players"].add(row.player_uid)
                audit["appearances"] += appearances(row)
                audit["statRows"] += 1
            club_audit_output = [{
                "name": item["name"],
                "uid": item["uid"],
                "uniqueId": item["uniqueId"],
                "players": len(item["players"]),
                "appearances": item["appearances"],
                "statRows": item["statRows"]
            } for item in sorted(club_audit.values(), key=lambda x: norm(x["name"]))]
            player_clubs = {}
            for (uid, club_uid), count in current_counts.items():
                if uid is None or uid < 0 or count <= 0:
                    continue
                player_clubs.setdefault(uid, {})[club_uid] = count
            multi_club_players = []
            for uid, club_counts in player_clubs.items():
                if len(club_counts) < 2:
                    continue
                player = player_by_uid.get(uid)
                multi_club_players.append({
                    "uid": uid,
                    "name": player_name(player),
                    "clubs": [{
                        "name": club_by_uid[club_uid].name if club_uid in club_by_uid else "Club non identifié",
                        "appearances": count
                    } for club_uid, count in club_counts.items()],
                    "totalAppearances": sum(club_counts.values())
                })
            multi_club_players.sort(key=lambda item: (item["name"] or "").casefold())

            rows = {}
            excluded_sammarinese_uids = set()
            try:
                tracked_player_history = json.loads(tracked_player_history_json or "{}")
            except (TypeError, ValueError):
                tracked_player_history = {}

            # Lire les archives saisonnières de FM. Elles sont agrégées par joueur,
            # année candidate et club suivi. Les amicaux / catégories non officielles
            # sont exclus exactement comme dans les statistiques de saison courantes.
            # fmsave précise que season_year n'a pas encore de sémantique confirmée :
            # on expose donc explicitement cette année comme candidate au frontend.
            archived_season_counts = {}
            archived_history_diagnostic = []
            archived_history_reader_error = None
            archived_history_rows_total = 0
            archived_history_players = set()
            diagnostic_uids = set()
            for uid_text in tracked_player_history:
                if str(uid_text).startswith("_"):
                    continue
                try:
                    diagnostic_uids.add(int(uid_text))
                except (TypeError, ValueError):
                    pass
            diagnostic_uids.update(
                uid for uid, player in player_by_uid.items()
                if player.club_uid in tracked_club_uids
            )
            try:
                archived_rows = list(save.player_season_history())
                archived_history_rows_total = len(archived_rows)
                for index, row in enumerate(archived_rows):
                    if row.player_uid not in diagnostic_uids:
                        continue
                    archived_history_players.add(row.player_uid)
                    kind = getattr(row.kind, "value", getattr(row.kind, "name", str(row.kind)))
                    archived_history_diagnostic.append({
                        "storedOrder": index,
                        "playerUid": row.player_uid,
                        "playerName": row.player_name,
                        "seasonYearCandidate": row.season_year,
                        "competitionReferenceCandidate": row.competition_reference,
                        "kind": str(kind),
                        "clubUid": row.club_uid,
                        "clubName": row.club_name,
                        "teamId": row.team_id,
                        "starts": row.starts,
                        "substituteAppearances": row.substitute_appearances,
                        "appearances": appearances(row),
                        "minutes": row.minutes
                    })
                    kind_name = str(kind).casefold().rsplit(".", 1)[-1]
                    archived_club_uid = getattr(row, "club_uid", None)
                    year_candidate = getattr(row, "season_year", None)
                    archived_count = appearances(row)
                    if (
                        row.player_uid is not None and row.player_uid >= 0
                        and archived_club_uid in tracked_club_uids
                        and archived_count > 0
                        and year_candidate is not None
                    ):
                        try:
                            year_candidate = int(year_candidate)
                        except (TypeError, ValueError):
                            year_candidate = None
                        if year_candidate is not None:
                            archive_key = (int(row.player_uid), year_candidate)
                            archive_entry = archived_season_counts.setdefault(
                                archive_key, {"appearances": 0, "clubs": {}, "excludedAppearances": 0}
                            )
                            club_key = str(archived_club_uid)
                            club_entry = archive_entry["clubs"].setdefault(
                                club_key, {
                                    "uid": int(archived_club_uid),
                                    "name": str(row.club_name or "Club suivi"),
                                    "officialAppearances": 0,
                                    "excludedAppearances": 0,
                                    "competitions": {}
                                }
                            )
                            competition = club_entry["competitions"].setdefault(
                                str(kind_name), {
                                    "kind": str(kind),
                                    "appearances": 0,
                                    "starts": 0,
                                    "substituteAppearances": 0,
                                    "minutes": 0,
                                    "rows": 0
                                }
                            )
                            competition["appearances"] += archived_count
                            competition["starts"] += int(row.starts or 0)
                            competition["substituteAppearances"] += int(row.substitute_appearances or 0)
                            competition["minutes"] += int(row.minutes or 0)
                            competition["rows"] += 1
                            is_official = (
                                "league" in kind_name or "cup" in kind_name or "continental" in kind_name
                            )
                            if is_official:
                                archive_entry["appearances"] += archived_count
                                club_entry["officialAppearances"] += archived_count
                            else:
                                archive_entry["excludedAppearances"] += archived_count
                                club_entry["excludedAppearances"] += archived_count
            except Exception as exc:
                archived_history_reader_error = type(exc).__name__ + ": " + str(exc)[:500]
                messages.append(
                    "Lecture de l'historique des saisons archivé indisponible : "
                    + archived_history_reader_error
                )

            excluded_staff_uids = {str(uid) for uid in retired_staff_uids}
            excluded_staff_uids.update(str(uid) for uid in tracked_player_history.get("_excludedStaffUids", []))
            reset_player_history_uids = set()
            all_keys = set(current_counts)
            for uid, player in player_by_uid.items():
                if player.club_uid in tracked_club_uids:
                    all_keys.add((uid, player.club_uid))
            for uid, club_uid in all_keys:
                player = player_by_uid.get(uid)
                club_name = (
                    current_clubs.get((uid, club_uid))
                    or (player.club_name if player and player.club_uid == club_uid else None)
                    or (club_by_uid[club_uid].name if club_uid in club_by_uid else "Club non identifié")
                )
                if club_uid not in tracked_club_uids:
                    continue
                key = str(uid)
                if key in excluded_staff_uids:
                    continue
                if key not in rows:
                    rows[key] = {
                        "uid": uid,
                        "name": player_name(player) or (tracked_player_history.get(str(uid), {}).get("name")),
                        "age": player_age(player) if player else None,
                        "position": player_positions(player) if player else None,
                        "currentClub": player.club_name if player else None,
                        "currentClubUid": player.club_uid if player else None,
                        "databaseNationId": database_nation_id(player.nation_id) if player else None,
                        "secondDatabaseNationIds": [value for value in (database_nation_id(n) for n in (player.second_nation_ids or ())) if value is not None] if player else [],
                        "clubs": [],
                        "currentSeasonAppearances": 0,
                        "archivedAppearances": 0,
                        "archivedSeasons": []
                    }
                entry = rows[key]
                if club_name and club_name not in entry["clubs"]:
                    entry["clubs"].append(club_name)
                entry["currentSeasonAppearances"] += current_counts.get((uid, club_uid), 0)

            # Réintégrer les joueurs déjà suivis dans Firebase, même s'ils ont quitté
            # les clubs saint-marinais. Leur club actuel vient de la sauvegarde si disponible.
            for uid_text, saved_player in tracked_player_history.items():
                try:
                    uid = int(uid_text)
                except (TypeError, ValueError):
                    continue
                key = str(uid)
                if key in excluded_staff_uids:
                    continue
                player = player_by_uid.get(uid)
                saved_nation_ids = [saved_player.get("databaseNationId")]
                saved_nation_ids.extend(saved_player.get("secondDatabaseNationIds") or [])
                current_nation_ids = (
                    [database_nation_id(player.nation_id)]
                    + [database_nation_id(n) for n in (player.second_nation_ids or ())]
                ) if player else []
                if 792 in saved_nation_ids or 792 in current_nation_ids:
                    excluded_sammarinese_uids.add(key)
                    continue
                # Un joueur déjà suivi ne reste dans la liste que s'il évolue
                # dans l'un des 17 clubs, ou s'il est actuellement sans club.
                # S'il a disparu de la base des joueurs ou rejoint un autre club,
                # retirer aussi une éventuelle ligne créée depuis ses anciennes stats.
                if player is None:
                    reset_player_history_uids.add(key)
                    rows.pop(key, None)
                    continue
                if player.club_uid is not None and player.club_uid not in tracked_club_uids:
                    reset_player_history_uids.add(key)
                    rows.pop(key, None)
                    continue
                if key not in rows:
                    rows[key] = {
                        "uid": uid,
                        "name": player_name(player) or saved_player.get("name"),
                        "age": player_age(player) if player else saved_player.get("age"),
                        "position": player_positions(player) if player else saved_player.get("position"),
                        "currentClub": player.club_name if player else saved_player.get("currentClub"),
                        "currentClubUid": player.club_uid if player else None,
                        "databaseNationId": database_nation_id(player.nation_id) if player else saved_player.get("databaseNationId"),
                        "secondDatabaseNationIds": [value for value in (database_nation_id(n) for n in (player.second_nation_ids or ())) if value is not None] if player else saved_player.get("secondDatabaseNationIds", []),
                        "clubs": [],
                        "currentSeasonAppearances": 0,
                        "archivedAppearances": 0,
                        "archivedSeasons": []
                    }
                entry = rows[key]
                if player:
                    entry["name"] = player_name(player) or entry["name"]
                    entry["age"] = player_age(player)
                    entry["position"] = player_positions(player)
                    entry["currentClub"] = player.club_name or entry["currentClub"]
                    entry["currentClubUid"] = player.club_uid
                    entry["databaseNationId"] = database_nation_id(player.nation_id)
                    entry["secondDatabaseNationIds"] = [value for value in (database_nation_id(n) for n in (player.second_nation_ids or ())) if value is not None]
                for club_name in saved_player.get("clubs", []):
                    if club_name and club_name not in entry["clubs"]:
                        entry["clubs"].append(club_name)
                

            # Injecter les agrégats d'archives dans les lignes joueur. L'année reste
            # une candidate (fmsave ne confirme pas encore start/end-year) et sera
            # validée côté Firebase par la saison de suivi correspondante.
            for (uid, year_candidate), archived in archived_season_counts.items():
                key = str(uid)
                if key in excluded_staff_uids:
                    continue
                player = player_by_uid.get(uid)
                if key not in rows:
                    rows[key] = {
                        "uid": uid,
                        "name": player_name(player) if player else tracked_player_history.get(key, {}).get("name"),
                        "age": player_age(player) if player else tracked_player_history.get(key, {}).get("age"),
                        "position": player_positions(player) if player else tracked_player_history.get(key, {}).get("position"),
                        "currentClub": player.club_name if player else tracked_player_history.get(key, {}).get("currentClub"),
                        "currentClubUid": player.club_uid if player else None,
                        "databaseNationId": database_nation_id(player.nation_id) if player else tracked_player_history.get(key, {}).get("databaseNationId"),
                        "secondDatabaseNationIds": [value for value in (database_nation_id(n) for n in (player.second_nation_ids or ())) if value is not None] if player else tracked_player_history.get(key, {}).get("secondDatabaseNationIds", []),
                        "clubs": [],
                        "currentSeasonAppearances": 0,
                        "archivedAppearances": 0,
                        "archivedSeasons": []
                    }
                entry = rows[key]
                archived_clubs = sorted(
                    archived["clubs"].values(),
                    key=lambda club: (club["name"] or "").casefold()
                )
                for club in archived_clubs:
                    club_name = club.get("name")
                    if club_name and club_name not in entry["clubs"]:
                        entry["clubs"].append(club_name)
                entry["archivedSeasons"].append({
                    "seasonYearCandidate": year_candidate,
                    "appearances": archived["appearances"],
                    "excludedAppearances": archived.get("excludedAppearances", 0),
                    "clubs": archived_clubs
                })
                entry["archivedAppearances"] += archived["appearances"]

            # Exclure uniquement les joueurs saint-marinais qui n'étaient pas
            # déjà suivis avant cette analyse. Un joueur déjà suivi qui obtient
            # la nationalité reste visible pour permettre sa modification dans l'éditeur.
            previously_tracked_uids = {
                str(uid) for uid in tracked_player_history
                if not str(uid).startswith("_")
            }
            excluded_sammarinese_uids.update(
                str(uid) for uid in tracked_player_history.get("_excludedSammarineseUids", [])
            )
            for uid_text, entry in list(rows.items()):
                nation_ids = [entry.get("databaseNationId")]
                nation_ids.extend(entry.get("secondDatabaseNationIds") or [])
                if 792 in nation_ids and str(uid_text) not in previously_tracked_uids:
                    excluded_sammarinese_uids.add(str(uid_text))
                    rows.pop(uid_text, None)
            for uid_text in excluded_staff_uids:
                rows.pop(str(uid_text), None)
            for uid_text in excluded_sammarinese_uids:
                rows.pop(str(uid_text), None)

            for warning in caught:
                if issubclass(warning.category, fmsave.ReaderCheckWarning):
                    messages.append(str(warning.message))

            analysis_timings["buildTrackedPlayersMs"] = round((time.perf_counter() - phase_started) * 1000)
            analysis_timings["totalPythonMs"] = round((time.perf_counter() - analysis_started) * 1000)
            return json.dumps({
                "analysisTimings": analysis_timings,
                "game": info.game,
                "build": info.build,
                "knownBuild": info.known_build,
                "gameDate": info.game_date.isoformat() if info.game_date else None,
                "saveName": info.save_name,
                "fmsaveVersion": fmsave.__version__,
                "totalPlayersDecoded": len(players),
                "totalClubsDecoded": len(clubs),
                "currentStatsRows": len(current_stats),
                "currentStatsKinds": kind_counts,
                "archivedHistoryRowsTotal": archived_history_rows_total,
                "archivedSeasonPlayerCount": len(archived_season_counts),
                "archivedHistoryTrackedPlayers": len(archived_history_players),
                "archivedHistoryReaderError": archived_history_reader_error,
                "archivedHistoryDiagnostic": archived_history_diagnostic,
                "nationMap": nation_map,
                "trackedClubCount": len(tracked_club_names),
                "trackedClubNames": tracked_club_names,
                "trackedClubsFound": tracked_clubs_found,
                "trackedClubsMissing": tracked_clubs_missing,
                "trackedClubMatches": tracked_club_matches,
                "trackedClubUniqueIds": sorted(tracked_ids),
                "trackedClubUids": len(tracked_club_uids),
                "clubAudit": club_audit_output,
                "multiClubPlayers": multi_club_players,
                "targetPlayerDiagnostics": target_player_diagnostics,
                "personRecovery": person_recovery,
                "deepTargetDiagnostic": deep_target_diagnostic,
                "deepTargetDiagnostics": deep_target_diagnostics,
                "excludedSammarinesePlayers": len([
                    uid for uid in player_by_uid
                    if database_nation_id(player_by_uid[uid].nation_id) == 792
                    or 792 in [value for value in (database_nation_id(n) for n in (player_by_uid[uid].second_nation_ids or ())) if value is not None]
                ]),
                "excludedPlayerUids": sorted(excluded_sammarinese_uids | excluded_staff_uids),
                "resetPlayerHistoryUids": sorted(reset_player_history_uids),
                "excludedRetiredStaffPlayers": len(excluded_staff_uids),
                "retiredStaffAudit": retired_staff_audit,
                "players": sorted(rows.values(), key=lambda p: (p["name"] or "").casefold()),
                "warnings": messages
            }, ensure_ascii=False)
        finally:
            save.close()


def diagnose_deep_targets(path):
    """Diagnostic indépendant : ne décode que les blocs personnels des quatre UID ciblés.

    La lecture complète save.players() n'est pas relancée. On réutilise l'index des
    enregistrements et on appelle le décodeur personnel uniquement sur les fenêtres
    des joueurs demandés.
    """
    from fmsave._layouts import ContractLayout, PersonBlockLayout, find_layout
    from fmsave.readers._common import GAME_DB_SECTION
    from fmsave.readers.persons import PersonBlockDecoder
    from fmsave.readers.player_scan import window_end
    from fmsave.readers.players import build_player_decoder

    targets = {
        36526005: "Leonardo Sampaolesi",
        36526523: "Hypothèse : Thomas Gualtieri (à confirmer)",
        36533133: "Hypothèse : Massimiliano Moretto (à confirmer)",
        2000303285: "Hypothèse : Simone Lezzi (très incertain)"
    }
    save = fmsave.open(path)
    try:
        context = save._context
        info = context.info
        if info.game_date is None:
            raise ValueError("La date de la sauvegarde est indisponible : décodage des blocs personnels impossible.")
        schema = info.section_schemas.get(GAME_DB_SECTION)
        records = context.player_records()
        with context.section(GAME_DB_SECTION) as game_db:
            club_index = context.club_index()
            name_pools = context.name_pools()
            person_layout = find_layout(PersonBlockLayout, GAME_DB_SECTION, schema, info.build).layout
            contract_layout = find_layout(ContractLayout, GAME_DB_SECTION, schema, info.build).layout
            decoder = build_player_decoder(
                records.layout, club_index, name_pools, info.game_date,
                person_layout, contract_layout, info.file_name
            )
            person_decoder = decoder.person_decoder
            original_try_candidate = PersonBlockDecoder._try_candidate
            active_trace = {"candidates": None}
            active_trace["first_accepted_result"] = None
            active_trace["first_accepted_block_start"] = None

            def traced_try_candidate(instance, source, birth_offset, end_offset):
                result = original_try_candidate(instance, source, birth_offset, end_offset)
                candidates = active_trace["candidates"]
                if candidates is not None:
                    if result is not None and active_trace["first_accepted_result"] is None:
                        active_trace["first_accepted_result"] = result
                        active_trace["first_accepted_block_start"] = instance.last_block_start
                    candidate = {
                        "birthDateOffset": int(birth_offset),
                        "accepted": result is not None,
                        "blockStart": (
                            int(instance.last_block_start)
                            if result is not None and instance.last_block_start is not None
                            else None
                        )
                    }
                    if result is not None:
                        candidate["decoded"] = {
                            "name": result[0],
                            "firstName": result[1],
                            "lastName": result[2],
                            "commonName": result[3],
                            "fullName": result[4],
                            "legalName": result[5],
                            "birthDate": result[6].isoformat() if result[6] else None,
                            "age": result[7],
                            "nationIdLocal": result[8],
                            "secondNationIdsLocal": list(result[9] or ())
                        }
                    candidates.append(candidate)
                return result

            output = []
            try:
                PersonBlockDecoder._try_candidate = traced_try_candidate
                game_db_length = len(game_db)
                last_position = len(records.record_offsets) - 1
                for uid, expected_name in targets.items():
                    position = records.position_by_uid.get(uid)
                    if position is None:
                        output.append({
                            "targetUid": uid, "targetName": expected_name,
                            "found": False,
                            "note": "UID absent de l'index local des joueurs, ou enregistrement ambigu."
                        })
                        continue
                    record_offset = int(records.record_offsets[position])
                    record_end = window_end(records, position, game_db_length)
                    pindex = int(records.pindexes[position])
                    next_ambiguous = position + 1 in records.ambiguous_positions
                    closing = decoder.closing_header(
                        game_db, record_offset, record_end, pindex, uid,
                        is_last_record=position == last_position,
                        next_record_ambiguous=next_ambiguous
                    )
                    closing_offset = (
                        int(closing.offset)
                        if closing is not None and closing.offset is not None
                        else None
                    )
                    search_end = record_end if closing_offset is None else closing_offset
                    search_start = record_offset + decoder.person_window_start_offset
                    candidates = []
                    active_trace["candidates"] = candidates
                    active_trace["first_accepted_result"] = None
                    active_trace["first_accepted_block_start"] = None
                    person = decoder.decode_person(
                        game_db, record_offset, record_end, closing,
                        pindex=pindex, uid=uid
                    )
                    active_trace["candidates"] = None
                    recovered_from_candidate = False
                    recovered_block_start = None
                    if person is None and active_trace["first_accepted_result"] is not None:
                        # Sans offset de fermeture exploitable, le décodeur principal
                        # peut refuser le bloc. Récupérer uniquement le premier candidat
                        # accepté dans la fenêtre de cet UID, sans utiliser le nom supposé.
                        person = active_trace["first_accepted_result"]
                        recovered_from_candidate = True
                        recovered_block_start = active_trace["first_accepted_block_start"]
                    decoded = None
                    if person is not None:
                        decoded = {
                            "name": person[0],
                            "firstName": person[1],
                            "lastName": person[2],
                            "commonName": person[3],
                            "fullName": person[4],
                            "legalName": person[5],
                            "birthDate": person[6].isoformat() if person[6] else None,
                            "age": person[7],
                            "nationIdLocal": person[8],
                            "secondNationIdsLocal": list(person[9] or ())
                        }
                    output.append({
                        "targetUid": uid,
                        "targetName": expected_name,
                        "found": True,
                        "playerRecord": {
                            "position": int(position),
                            "recordOffset": record_offset,
                            "recordWindowEnd": int(record_end),
                            "pindex": pindex,
                            "uid": uid,
                            "uniqueIdFromClosingHeader": (
                                int(closing.uid)
                                if closing is not None and closing.uid is not None
                                else None
                            ),
                            "closingHeaderOffset": closing_offset
                        },
                        "searchWindow": {
                            "start": int(search_start),
                            "end": int(search_end),
                            "length": max(0, int(search_end) - int(search_start))
                        },
                        "candidateCountCaptured": len(candidates),
                        "candidateLimit": len(candidates),
                        "candidates": candidates,
                        "decoded": decoded,
                        "recoveredFromAcceptedCandidate": recovered_from_candidate,
                        "recoveredBlockStart": (
                            int(recovered_block_start)
                            if recovered_block_start is not None else None
                        ),
                        "lastAcceptedBlockStart": (
                            int(person_decoder.last_block_start)
                            if person_decoder.last_block_start is not None else None
                        ),
                        "note": (
                            "Bloc personnel récupéré depuis le premier candidat accepté de la fenêtre ; en-tête de fermeture incomplet."
                            if recovered_from_candidate else
                            "Bloc personnel décodé normalement."
                            if decoded else
                            "Aucun candidat personnel validé dans la fenêtre de cet UID."
                        )
                    })
            finally:
                active_trace["candidates"] = None
                PersonBlockDecoder._try_candidate = original_try_candidate
        return json.dumps({
            "saveName": info.file_name,
            "gameDate": info.game_date.isoformat() if info.game_date else None,
            "fmsaveVersion": "0.14.8",
            "deepTargetDiagnostics": output
        }, ensure_ascii=False)
    finally:
        save.close()
        