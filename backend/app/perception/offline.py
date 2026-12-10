"""OfflineAnalyzer: deterministic, network-free extraction of detections from text.

Approach: split the description into clauses, find object nouns ("truck",
"person in red jacket"), and attach the modifiers around each noun (colour,
make, model, garment, action). Handles plurals ("two people ... one in red
jacket, one in grey coat"), negation ("no smoke"), hedging ("possibly a person
or an animal" -> one low-confidence detection) and gate open/closed state.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.models import Detection
from app.perception.base import make_label

COLORS = ["white", "black", "grey", "gray", "silver", "red", "blue", "green", "yellow", "orange",
          "brown", "dark", "navy", "maroon", "beige", "purple", "pink", "hi-vis"]
MAKES = {"ford": "Ford", "toyota": "Toyota", "honda": "Honda", "tesla": "Tesla", "chevrolet": "Chevrolet",
         "chevy": "Chevrolet", "bmw": "BMW", "nissan": "Nissan", "hyundai": "Hyundai", "mahindra": "Mahindra",
         "tata": "Tata", "suzuki": "Suzuki", "kia": "Kia"}
# model -> (make, model, subtype, body style)
MODELS = {"f150": ("Ford", "F150", "truck", "pickup"), "corolla": ("Toyota", "Corolla", "car", "sedan"),
          "civic": ("Honda", "Civic", "car", "sedan"), "camry": ("Toyota", "Camry", "car", "sedan"),
          "silverado": ("Chevrolet", "Silverado", "truck", "pickup"), "hilux": ("Toyota", "Hilux", "truck", "pickup"),
          "scorpio": ("Mahindra", "Scorpio", "suv", "suv"), "swift": ("Suzuki", "Swift", "car", "hatchback")}
BODIES = {"hatchback": "hatchback", "sedan": "sedan", "pickup": "pickup", "suv": "suv", "estate": "estate",
          "coupe": "coupe"}
GARMENTS = {"hoodie": "hoodie", "jacket": "jacket", "coat": "coat", "vest": "vest", "vests": "vest",
            "overalls": "overalls", "uniform": "uniform", "cap": "cap", "hat": "hat", "shirt": "shirt",
            "t-shirt": "t-shirt", "mask": "mask", "helmet": "helmet", "jeans": "jeans"}

# noun phrase -> (type, subtype or role). Longest phrases are matched first.
NOUNS: dict[str, tuple[str, str]] = {
    "security guard": ("person", "guard"), "staff members": ("person", "staff member"),
    "staff member": ("person", "staff member"), "pickup truck": ("vehicle", "truck"),
    "person": ("person", "person"), "people": ("person", "person"), "man": ("person", "person"),
    "woman": ("person", "person"), "figure": ("person", "person"), "individual": ("person", "person"),
    "intruder": ("person", "intruder"), "courier": ("person", "courier"), "gardener": ("person", "gardener"),
    "worker": ("person", "worker"), "guard": ("person", "guard"), "driver": ("person", "driver"),
    "visitor": ("person", "visitor"), "pedestrian": ("person", "person"), "someone": ("person", "person"),
    "child": ("person", "child"), "persons": ("person", "person"), "men": ("person", "person"),
    "truck": ("vehicle", "truck"), "pickup": ("vehicle", "truck"), "lorry": ("vehicle", "truck"),
    "van": ("vehicle", "van"), "car": ("vehicle", "car"), "cars": ("vehicle", "car"),
    "sedan": ("vehicle", "car"), "hatchback": ("vehicle", "car"), "suv": ("vehicle", "suv"),
    "estate": ("vehicle", "car"), "coupe": ("vehicle", "car"),
    "motorcycle": ("vehicle", "motorcycle"), "motorbike": ("vehicle", "motorcycle"),
    "scooter": ("vehicle", "motorcycle"), "vehicle": ("vehicle", "vehicle"), "vehicles": ("vehicle", "vehicle"),
    "bus": ("vehicle", "bus"),
    "dog": ("animal", "dog"), "cat": ("animal", "cat"), "fox": ("animal", "fox"), "deer": ("animal", "deer"),
    "bird": ("animal", "bird"), "birds": ("animal", "bird"), "animal": ("animal", "animal"),
    "smoke": ("hazard", "smoke"), "fire": ("hazard", "fire"), "flames": ("hazard", "fire"),
    "flame": ("hazard", "fire"), "burning": ("hazard", "fire"),
}
NOUNS.update({m: ("vehicle", spec[2]) for m, spec in MODELS.items()})
PLURALS = {"people", "cars", "vehicles", "staff members", "birds", "persons", "men"}
NUMBERS = {"two": 2, "three": 3, "four": 4, "five": 5, "several": 3, "a few": 3, "a group of": 4, "group": 4}
ACTIONS = ["entering", "leaving", "exiting", "parked", "parking", "stopped", "idling", "standing", "pacing",
           "loitering", "walking", "running", "climbing", "crouching", "trying", "carrying", "looking",
           "moving", "unloading", "mowing", "trimming", "inspecting", "checking", "opening", "crossing",
           "barking", "sitting", "hiding", "rising", "spreading", "driving", "waiting", "approaching"]
HEDGES = ["possibly", "maybe", "blurry", "unclear", "might be", "appears to be", "could be", "unidentified object",
          "hard to tell", "obscured"]
NEGATORS = {"no", "without", "not", "nobody", "never"}
VEHICLE_ACTIONS = {"parked", "parking", "idling", "driving", "stopped"}
NOT_A_NOUN_AFTER = {"door", "doors", "park", "handle", "handles", "keys", "lot", "alarm"}

GATE_OPEN = re.compile(r"\bgate\b[^.;]*?\b(left open|still open|wide open|is open|open)\b|\bopen gate\b")
GATE_CLOSED = re.compile(r"\bgate\b[^.;]*?\b(closed|locked|shut)\b")
CLAUSE_SPLIT = re.compile(r"[,;]| and | while | but |\. ")
NOUN_RE = re.compile(r"\b(" + "|".join(sorted(map(re.escape, NOUNS), key=len, reverse=True)) + r")\b")


@dataclass
class _Mention:
    start: int
    end: int
    noun: str
    type: str
    sub: str
    attrs: dict[str, str] = field(default_factory=dict)


def normalize(text: str) -> str:
    t = text.lower().strip()
    t = re.sub(r"\bf[- ]?150\b", "f150", t)
    t = t.replace("gray", "grey").replace("hi vis", "hi-vis").replace("high-vis", "hi-vis")
    return re.sub(r"\s+", " ", t)


class OfflineAnalyzer:
    """Rule/regex perception. Fast (~0.1 ms/frame), deterministic, no API needed."""

    name = "offline"

    def analyze(self, description: str) -> tuple[list[Detection], str]:
        text = normalize(description or "")
        if not text:
            return [], "offline"
        detections: list[Detection] = []
        gate = self._gate_state(text)
        if gate:
            detections.append(gate)
        pending_plural: Detection | None = None
        for clause in [c.strip() for c in CLAUSE_SPLIT.split(text) if c and c.strip()]:
            # "one in red jacket" refines an earlier plural ("two people")
            m = re.match(r"^(?:one|another|the other)\s+(?:in|wearing)\s+(.*)$", clause)
            if m and pending_plural is not None:
                person = Detection(type="person", attributes={"role": pending_plural.attributes.get("role", "person")},
                                   text=clause, confidence=pending_plural.confidence)
                self._person_attrs(m.group(1), person.attributes)
                person.action = self._action(clause, True) or pending_plural.action
                detections.append(person)
                pending_plural.attributes["_refined"] = str(int(pending_plural.attributes.get("_refined", "0")) + 1)
                continue
            for det in self._clause(clause):
                if det.type == "person" and det.attributes.get("count", "1") != "1":
                    pending_plural = det
                detections.append(det)
        # Hedged descriptions ("blurry figure, possibly a person or an animal")
        # collapse into ONE low-confidence detection instead of several guesses.
        objs = [d for d in detections if d.type not in ("gate",)]
        if objs and any(h in text for h in HEDGES):
            kinds = sorted({d.type for d in objs})
            first = objs[0]
            amb = Detection(type=first.type, text=text, confidence=0.4, action=first.action,
                            attributes={"role": "person"} if first.type == "person" else {})
            if len(kinds) > 1:
                amb.attributes["ambiguous"] = "|".join(kinds)
            detections = [d for d in detections if d.type == "gate"] + [amb]
        # "smoke and flames" -> one hazard, the most severe
        hazards = [d for d in detections if d.type == "hazard"]
        if len(hazards) > 1:
            keep = next((h for h in hazards if h.subtype == "fire"), hazards[0])
            if keep.subtype == "fire":
                keep.attributes.update({k: v for h in hazards for k, v in h.attributes.items()})
            detections = [d for d in detections if d.type != "hazard" or d is keep]
        # A plural fully described by "one in ..." clauses is replaced by its parts.
        out = []
        for d in detections:
            refined = int(d.attributes.pop("_refined", "0"))
            if refined and refined >= int(d.attributes.get("count", "1")):
                continue
            out.append(d)
        for d in out:
            d.label = make_label(d)
        return out, "offline"

    # ---- helpers ---------------------------------------------------------
    @staticmethod
    def _gate_state(text: str) -> Detection | None:
        if "garage door" in text and "gate" not in text:
            return None
        if GATE_OPEN.search(text) and not re.search(r"\bopening the garage\b", text):
            return Detection(type="gate", attributes={"state": "open"}, text=text, confidence=0.9)
        if GATE_CLOSED.search(text):
            return Detection(type="gate", attributes={"state": "closed"}, text=text, confidence=0.9)
        return None

    def _clause(self, clause: str) -> list[Detection]:
        words = clause.split()
        mentions: list[_Mention] = []
        for m in NOUN_RE.finditer(clause):
            noun = m.group(1)
            if noun == "gate":
                continue
            after = clause[m.end():].split()[:1]
            if after and after[0] in NOT_A_NOUN_AFTER:
                continue  # "car door handles", "car park"
            before = clause[: m.start()].split()[-2:]
            if any(w in NEGATORS for w in before):
                continue  # "no smoke", "no people nearby"
            typ, sub = NOUNS[noun]
            mentions.append(_Mention(m.start(), m.end(), noun, typ, sub))
        if not mentions:
            return []
        # Merge adjacent nouns that describe one thing: "Ford F150 pickup truck".
        merged: list[_Mention] = []
        for mt in mentions:
            if merged and merged[-1].type == mt.type and not clause[merged[-1].end:mt.start].strip():
                merged[-1].end = mt.end
                if merged[-1].sub == "vehicle":
                    merged[-1].sub = mt.sub
                continue
            merged.append(mt)

        dets = []
        for i, mt in enumerate(merged):
            prev_end = merged[i - 1].end if i else 0
            next_start = merged[i + 1].start if i + 1 < len(merged) else len(clause)
            pre = clause[prev_end:mt.start]
            post = clause[mt.end:next_start]
            span_nouns = clause[mt.start:mt.end]
            plural = mt.noun in PLURALS or span_nouns.split()[-1] in PLURALS
            count = self._count(pre) or (2 if plural else 1)
            is_p = mt.type == "person"
            d = Detection(type=mt.type, text=clause, confidence=0.9,
                          action=self._action(post, is_p) or self._action(clause, is_p))
            if mt.type == "vehicle":
                if plural and not any(c in pre.split()[-3:] for c in COLORS):
                    continue  # "the parked cars": scenery, not a tracked object
                near = " ".join(pre.split()[-4:])  # modifiers sit right before the noun
                self._vehicle_attrs(near + " " + span_nouns, d.attributes)
                d.subtype = d.attributes.pop("_subtype", None) or mt.sub
                if "no number plate" in clause or "no plates" in clause or "no plate" in clause:
                    d.attributes["plates"] = "none"
            elif mt.type == "person":
                d.attributes["role"] = mt.sub
                self._person_attrs(post, d.attributes)
                if "garment" not in d.attributes:
                    self._person_attrs(pre, d.attributes)
                if count > 1:
                    d.attributes["count"] = str(count)
            elif mt.type == "hazard":
                d.subtype = mt.sub
                for w in ("thin", "thick", "black", "grey", "heavy", "light"):
                    if w in pre.split():
                        d.attributes["intensity"] = (d.attributes.get("intensity", "") + " " + w).strip()
                if mt.sub == "fire" or "flames" in clause:
                    d.subtype = "fire"
            else:
                d.subtype = mt.sub
            dets.append(d)
        return dets

    @staticmethod
    def _count(pre: str) -> int | None:
        for word, n in NUMBERS.items():
            if re.search(rf"\b{word}\b", pre):
                return n
        return None

    @staticmethod
    def _action(text: str, person: bool = False) -> str | None:
        """Earliest action verb in the text ('parking lot' is a place, not an action)."""
        text = text.replace("parking lot", "lot")
        best = None
        for a in ACTIONS:
            if person and a in VEHICLE_ACTIONS:
                continue
            m = re.search(rf"\b{a}\b", text)
            if m and (best is None or m.start() < best[0]):
                best = (m.start(), a)
        return best[1] if best else None

    @staticmethod
    def _vehicle_attrs(text: str, attrs: dict[str, str]) -> None:
        words = text.split()
        for w in words:
            if w in COLORS and "color" not in attrs:
                attrs["color"] = w
            if w in MAKES:
                attrs["make"] = MAKES[w]
            if w in BODIES:
                attrs["body"] = BODIES[w]
            if w in MODELS:
                make, model, sub, body = MODELS[w]
                attrs.update(make=make, model=model, _subtype=sub, body=body)

    @staticmethod
    def _person_attrs(text: str, attrs: dict[str, str]) -> None:
        words = text.split()
        for i, w in enumerate(words):
            if w in GARMENTS and "garment" not in attrs:
                attrs["garment"] = GARMENTS[w]
                if i > 0 and words[i - 1] in COLORS:
                    attrs["color"] = words[i - 1]
