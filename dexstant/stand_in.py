"""Kullanım hakkı dolan modelin yerine işi sürdürecek modeli seçer. Kullanıcının seçtiği model değişmez."""
import re

from . import accounts, claude_code, local_models, openrouter

REST, PAUSE = 15 * 60, 2 * 60  # hakkı dolan, yalnızca yoğun olan model bu kadar sonra yeniden denenir, sn
SIGNED_IN = ("chatgpt", "claude_code", "antigravity")  # abonelikle çalışanlar


def used_up(error) -> bool:
    """Hata kullanım hakkının ya da bakiyenin bittiğini mi söylüyor?"""
    return getattr(error, "code", None) in (402, 429) or bool(re.search(r"credit balance|insufficient_quota", str(error), re.I))


def key(provider, model=None) -> str:
    """Aynı hakkı paylaşanlar: OpenRouter'ın ücretsiz modelleri ücretlilerden ayrı sayılır."""
    return "openrouter:free" if provider == "openrouter" and accounts.model_id(provider, model).endswith(":free") else provider


def title(provider, model=None) -> str:
    return accounts.model_title(provider, model) if provider in ("ollama", "openrouter") else accounts.PROVIDERS[provider][0]


def _local():
    """Bilgisayardaki en uygun model; yoksa None. Ollama kapalıysa açar."""
    if not local_models.ensure_running():
        return None
    have, rating = local_models.installed() or [], local_models.rate(local_models.hardware())
    fit = [id for id, _, _ in local_models.CATALOG if id in have and rating[id] != "büyük"]
    chosen = accounts.last().get("ollama")
    return chosen if chosen in fit else next((id for id in fit if rating[id] == "önerilen"), fit[-1] if fit else None)


def options(spent):
    """Sırayla denenecekler: (hesap, model, ücretli mi). Önce abonelikler, sonra ücretsiz modeller, yerel model ve en son kullandıkça ödenenler.
    spent: hakkı dolmuş olanlar. Tembeldir: yerel modele ancak sıra ona gelirse bakılır."""
    ready, last, paid = accounts.ready(), accounts.last(), []
    for p in SIGNED_IN:
        if p in ready and p not in spent:
            if p == "claude_code" and claude_code.login() != "account":  # kayıtlı anahtar ya da bulut hesabı ücret yazar
                paid.append(p)
            else:
                yield p, last.get(p), False
    if "openrouter" in ready:
        id = accounts.model_id("openrouter", last.get("openrouter"))
        if "openrouter:free" not in spent:
            yield "openrouter", id if id.endswith(":free") else openrouter.DEFAULT, False
        if not id.endswith(":free"):
            paid.append("openrouter")
    if "ollama" not in spent and (id := _local()):
        yield "ollama", id, False
    for p in (*paid, *(p for p in accounts.KEYED if p in ready)):
        if p not in spent:
            yield p, last.get(p), True
