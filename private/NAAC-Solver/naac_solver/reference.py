# SPDX-License-Identifier: LicenseRef-NGPL-3.0
"""The entire source-facing interface seen by a repair pass."""
import numpy as np

from .kinematics import norm


class Reference:
    def __init__(self, folder, frames, source_hash):
        path = folder/'0'/'Reference.npz'
        if not path.is_file():
            raise ValueError('缺少原动作预热数据，请从原动作重新开始任务')
        with np.load(path, allow_pickle=False) as z:
            if int(z['version']) != 1 or str(z['source_hash']) != source_hash:
                raise ValueError('预热数据与原动作不匹配')
            pairs, value = z['pairs'], z['direction']
            self.budget = float(z['budget_mm'])
        if (pairs.shape != (len(pairs), 2) or value.shape != (frames, len(pairs), 3)
                or not 0. <= self.budget <= 120. or not np.isfinite(value).all()
                or np.any(norm(value) > 1.001) or np.any(value[0])):
            raise ValueError('原动作预热数据无效或帧数不匹配')
        value.flags.writeable = False
        self.direction = {tuple(pair): value[:, j] for j, pair in enumerate(pairs.tolist())}

    def contacts(self, records, weights):
        """Never create requests. Guide only eligible cross-region penetrations."""
        result = {}
        for pair, pressure in weights.items():
            if pair not in self.direction:
                continue
            v = self.direction[pair]
            rows = [t for t in np.flatnonzero(pressure > 0.)
                    if records[t][pair]['grade'] == 'crossing'
                    and records[t][pair]['policy'] == 'strict'
                    and records[t][pair]['kind'] in ('independent', 'contained', 'extended')]
            if rows and np.any(v[rows]):
                result[pair] = np.zeros_like(v)
                result[pair][rows] = v[rows]
        return result

    def supports(self, parts, contacts):
        """One signed index per support link, one track per active region pair."""
        if not contacts:
            return None
        tracks = np.ascontiguousarray(list(contacts.values()), np.float64)
        tracks *= self.budget
        lookup = {pair: i+1 for i, pair in enumerate(contacts)}
        mapping = np.zeros(len(parts.links), np.int32)
        for j, pair in enumerate(parts.pairkey):
            if pair in lookup:
                positive = parts.region[parts.links[j, 0]] == pair[0]
                mapping[j] = lookup[pair] if positive else -lookup[pair]
        return mapping, tracks
