"""O que é de UM card enquanto vários cards rodam ao mesmo tempo no assistente.

Custos de IA (`custo_ia.DESTA_EXECUCAO`) e incertezas (`incertezas.ANOTADAS`) eram uma lista só para o processo
inteiro. Com um card por vez isso bastava; com vários em paralelo, o custo e as dúvidas de um card iam parar no
resultado do outro. `Lista` continua parecendo uma lista para quem usa, mas cada card (cada thread que chamou
`comecar`) vê a dele. Fora do assistente (demo, lote, painel) ninguém chama `comecar` e tudo fica numa lista só,
como antes.

Thread nova NÃO herda o card de quem a criou (é assim no Python): quem divide o trabalho em threads (as fotos
analisadas 8 por vez) passa a função por `levar(...)`.
"""
import contextvars

_pedido = contextvars.ContextVar("pedido", default=None)
_LISTAS = []


class Lista:
    """Lista que, dentro de um card, é a lista daquele card."""

    def __init__(self):
        self._var = contextvars.ContextVar(f"lista{len(_LISTAS)}", default=None)
        self._geral = []
        _LISTAS.append(self)

    def _atual(self):
        lista = self._var.get()
        return self._geral if lista is None else lista

    def append(self, item):
        self._atual().append(item)

    def extend(self, itens):
        self._atual().extend(itens)

    def clear(self):
        self._atual().clear()

    def __iter__(self):
        return iter(list(self._atual()))

    def __len__(self):
        return len(self._atual())

    def __bool__(self):
        return bool(self._atual())

    def __getitem__(self, i):
        return self._atual()[i]

    def __delitem__(self, i):
        del self._atual()[i]

    def __repr__(self):
        return repr(self._atual())


def comecar(pedido):
    """Chamar no começo de cada card, na thread dele: listas novas e vazias, só deste card."""
    _pedido.set(pedido)
    for lista in _LISTAS:
        lista._var.set([])


def pedido():
    """O card desta thread (None fora do assistente)."""
    return _pedido.get()


def levar(funcao):
    """A função, para rodar em outra thread como se fosse no card de quem chamou (ThreadPoolExecutor)."""
    contexto = contextvars.copy_context()

    def no_card(*args, **kwargs):
        return contexto.copy().run(funcao, *args, **kwargs)  # cópia: duas threads não entram no mesmo contexto
    return no_card
