"""Arquitecturas PyTorch de ``ml.MLP`` y ``ml.LSTM``.

Viven a nivel de módulo (no dentro de ``ajustar``) para que los modelos entrenados se puedan serializar con joblib.
El orden de creación de las capas es el original: con la misma semilla dan los mismos pesos iniciales.
"""

from __future__ import annotations

import torch


class RedMLP(torch.nn.Module):
    def __init__(self, p: int, h1: int, h2: int, dropout: float):
        super().__init__()
        self.f = torch.nn.Sequential(
            torch.nn.Linear(p, h1),
            torch.nn.ReLU(),
            torch.nn.Dropout(dropout),
            torch.nn.Linear(h1, h2),
            torch.nn.ReLU(),
            torch.nn.Dropout(dropout),
            torch.nn.Linear(h2, 1),
        )

    def forward(self, x):
        return self.f(x)


class RedLSTM(torch.nn.Module):
    def __init__(self, canales: int, oculta: int, n_estaticas: int, dropout: float):
        super().__init__()
        self.rnn = torch.nn.LSTM(canales, oculta, batch_first=True)
        self.est = torch.nn.Sequential(torch.nn.Linear(n_estaticas, 16), torch.nn.ReLU())
        self.cab = torch.nn.Sequential(
            torch.nn.Dropout(dropout), torch.nn.Linear(oculta + 16, 32), torch.nn.ReLU(), torch.nn.Linear(32, 1)
        )

    def forward(self, w, e):
        _, (hN, _) = self.rnn(w)
        return self.cab(torch.cat([hN[-1], self.est(e)], dim=1))
