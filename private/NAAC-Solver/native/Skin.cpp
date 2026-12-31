// SPDX-License-Identifier: LicenseRef-NGPL-3.0
// CPU linear blend skinning for candidate estimates only. Coordinates are mm.
#include <cmath>
#include <cstdint>
#include <cstddef>
#ifdef _WIN32
#define API extern "C" __declspec(dllexport)
#else
#define API extern "C" __attribute__((visibility("default")))
#endif

// CSR weights. Each row-major 3x4 matrix maps one source pose to a target pose.
API int cc_skin(int nv, int nb, int nw, const double* xyz, const double* matrix,
                const int32_t* offsets, const int32_t* joints,
                const double* weights, double* out) {
    if (nv <= 0 || nb <= 0 || nw < 0 || !xyz || !matrix || !offsets || !out ||
        (nw && (!joints || !weights)) || offsets[0] != 0 || offsets[nv] != nw) return -1;
    for (int b = 0; b < nb; ++b)
        for (int i = 0; i < 12; ++i)
            if (!std::isfinite(matrix[std::size_t(b)*12 + i])) return -2;
    for (int v = 0; v < nv; ++v) {
        const int start = offsets[v], end = offsets[v+1];
        if (start < 0 || end < start || end > nw) return -3;
        const double* p = xyz + std::size_t(v)*3;
        double sum = 0., point[3] = {};
        for (int k = start; k < end; ++k) {
            const int bone = joints[k];
            const double w = weights[k];
            if (bone < 0 || bone >= nb || !std::isfinite(w) || w < 0.) return -4;
            const double* m = matrix + std::size_t(bone)*12;
            for (int j = 0; j < 3; ++j, m += 4)
                point[j] += w*(m[0]*p[0] + m[1]*p[1] + m[2]*p[2] + m[3]);
            sum += w;
        }
        for (int j = 0; j < 3; ++j) {
            const double value = sum > 0. ? point[j]/sum : p[j];
            if (!std::isfinite(value)) return -5;
            out[std::size_t(v)*3 + j] = value;
        }
    }
    return 0;
}
