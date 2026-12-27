"""Customer-facing copy in English and Spanish. Every key exists in both; a test keeps it that way.

The Spanish was drafted with an AI assistant and has not been reviewed by a native-speaking editor yet.
"""

from __future__ import annotations

from datetime import date

LANGS = ("en", "es")

MESSAGES: dict[str, dict[str, str]] = {
    "en": {
        "lang_name": "English",
        "list_title": "Your payments",
        "list_intro": "Open a payment to see how it was matched, or to tell us it looks wrong.",
        "title": "Is this payment matched correctly?",
        "intro": "This is how we matched your payment. If it looks wrong, tell us. A person will check it.",
        "payment": "Your payment",
        "matched_to": "Matched to",
        "nothing_matched": "Nothing yet. We have not found a settlement for this payment.",
        "amount": "Amount", "date": "Date", "reference": "Reference", "payee": "Payee",
        "no_reference": "None on the bank line",
        "status": "Status",
        "what_happened": "What has happened so far",
        "first_decision": "Our first decision stays on record, even after a correction.",
        "form_title": "Tell us what is wrong",
        "reason_label": "What looks wrong?",
        "reason_wrong_payment": "It belongs to a different invoice",
        "reason_wrong_amount": "The amount is wrong",
        "reason_already_paid": "I already paid this",
        "reason_other": "Something else",
        "note_label": "Anything that would help us (optional)",
        "note_hint": "Please leave out card and account numbers. We remove the ones we recognize, but we may miss one.",
        "submit": "Send for review",
        "sent": "Sent. A person who did not make this match will check it.",
        "already_sent": "We already have your request. You do not need to send it again.",
        "human_title": "Talk to a person",
        "human_text": "You can ask for a person at any time, about any payment.",
        "human_button": "Ask for a person",
        "human_sent": "Done. The customer resolution team has your request.",
        "human_open": "You asked for a person. The customer resolution team has your request.",
        "error": "We could not confirm that. Please try again: sending it twice has no extra effect.",
        "back": "All your payments",
        "switch": "Español",
        "demo_note": "Demo with made-up companies and payments. No real money moves. No AI model is called.",
        "read_only": "This is a recorded example, so the form is switched off.",
        "filter_label": "Show", "filter_all": "All payments", "filter_open": "Being checked",
        "filter_done": "Settled", "filter_none": "No payments here. Choose another view.",
        "state_matched": "Matched automatically",
        "state_in_review": "Being checked by a person",
        "state_exception": "Waiting for the matching settlement",
        "state_resolved": "Matched by a person",
        "state_duplicate_closed": "Repeated bank line, ignored",
        "state_challenged": "You told us it looks wrong. A person is checking it.",
        "state_correction_approved": "You were right. The correction is being applied.",
        "state_corrected": "Corrected",
        "state_upheld": "Checked again and confirmed",
        "event_match_decided": "We looked for a match",
        "event_review_recorded": "A person made a decision",
        "event_challenged": "You told us it looks wrong",
        "event_corrected": "We corrected the match",
        "event_escalated": "You asked for a person",
        "event_answered": "A person answered you",
        "error_title": "You cannot open this page",
    },
    "es": {
        "lang_name": "Español",
        "list_title": "Sus pagos",
        "list_intro": "Abra un pago para ver cómo lo conciliamos o para avisarnos de un error.",
        "title": "¿Este pago está bien conciliado?",
        "intro": "Así conciliamos su pago. Si ve un error, avísenos. Una persona lo revisará.",
        "payment": "Su pago",
        "matched_to": "Conciliado con",
        "nothing_matched": "Todavía nada. No hemos encontrado una liquidación para este pago.",
        "amount": "Importe", "date": "Fecha", "reference": "Referencia", "payee": "Beneficiario",
        "no_reference": "No figura en la línea del banco",
        "status": "Estado",
        "what_happened": "Qué ha pasado hasta ahora",
        "first_decision": "Nuestra primera decisión queda registrada, incluso después de una corrección.",
        "form_title": "Díganos qué está mal",
        "reason_label": "¿Qué parece incorrecto?",
        "reason_wrong_payment": "Corresponde a otra factura",
        "reason_wrong_amount": "El importe no es correcto",
        "reason_already_paid": "Ya lo pagué",
        "reason_other": "Otra cosa",
        "note_label": "Algo que nos ayude a revisarlo (opcional)",
        "note_hint": "No incluya números de tarjeta ni de cuenta. Eliminamos los que "
                     "reconocemos, pero podría quedar alguno.",
        "submit": "Enviar para revisión",
        "sent": "Enviado. Lo revisará una persona que no hizo esta conciliación.",
        "already_sent": "Ya tenemos su solicitud. No hace falta enviarla otra vez.",
        "human_title": "Hablar con una persona",
        "human_text": "Puede pedir hablar con una persona en cualquier momento y sobre cualquier pago.",
        "human_button": "Pedir una persona",
        "human_sent": "Listo. El equipo de atención al cliente tiene su solicitud.",
        "human_open": "Usted pidió hablar con una persona. El equipo de atención al cliente tiene su solicitud.",
        "error": "No pudimos confirmar el envío. Inténtelo de nuevo: enviarlo dos veces no tiene "
                 "ningún efecto adicional.",
        "back": "Todos sus pagos",
        "switch": "English",
        "demo_note": ("Demostración con empresas y pagos inventados. No se mueve dinero real. "
                      "No se llama a ningún modelo de IA."),
        "read_only": "Este es un ejemplo grabado, por eso el formulario está desactivado.",
        "filter_label": "Mostrar", "filter_all": "Todos los pagos", "filter_open": "En revisión",
        "filter_done": "Resueltos", "filter_none": "No hay pagos aquí. Elija otra vista.",
        "state_matched": "Conciliado automáticamente",
        "state_in_review": "Lo está revisando una persona",
        "state_exception": "A la espera de la liquidación correspondiente",
        "state_resolved": "Conciliado por una persona",
        "state_duplicate_closed": "Línea bancaria repetida, ignorada",
        "state_challenged": "Usted nos avisó de un error. Lo está revisando una persona.",
        "state_correction_approved": "Usted tenía razón. Estamos aplicando la corrección.",
        "state_corrected": "Corregido",
        "state_upheld": "Revisado de nuevo y confirmado",
        "event_match_decided": "Buscamos una coincidencia",
        "event_review_recorded": "Una persona tomó una decisión",
        "event_challenged": "Usted nos avisó de un error",
        "event_corrected": "Corregimos la conciliación",
        "event_escalated": "Usted pidió hablar con una persona",
        "event_answered": "Una persona le respondió",
        "error_title": "No puede abrir esta página",
    },
}

MONTHS = {"en": ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
                 "November", "December"],
          "es": ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
                 "noviembre", "diciembre"]}


def t(lang: str, key: str) -> str:
    return MESSAGES[lang][key]


def long_date(lang: str, iso: str) -> str:
    d = date.fromisoformat(iso[:10])
    month = MONTHS[lang][d.month - 1]
    return f"{d.day} de {month} de {d.year}" if lang == "es" else f"{month} {d.day}, {d.year}"
