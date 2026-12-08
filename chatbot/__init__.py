"""Asystent rejestracji samochodu – AC Pajace.

Architektura hybrydowa (docs/zrodla/05_model_chatbota.json):
  Użytkownik → kanał (Streamlit) → zabezpieczenia wejścia → przygotowanie tekstu →
  klasyfikator intencji i encje → zarządzanie dialogiem →
    · znana intencja  → szablony odpowiedzi,
    · pozostałe       → wyszukiwanie w bazie wiedzy → model językowy (OpenRouter) → zabezpieczenia wyjścia
  → odpowiedź (z przekazaniem do człowieka, gdy chatbot nie zna odpowiedzi).
"""

__version__ = "1.0.0"
