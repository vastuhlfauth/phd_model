"""Preallocated destination products for bounded searches (section 10.2)."""

from __future__ import annotations

import numpy as np
import numpy.typing as npt
from numba import njit


class SearchProducts:
    """Reusable outputs indexed by node, counted type, nearest type and bin.

    Costs are seconds, metres and kJ. O-D and nearest arrays are valid only up
    to their counts; curves contain non-cumulative opportunity counts.
    """

    def __init__(
        self,
        od_flags: npt.NDArray[np.bool_],
        counts: np.ndarray,
        nearest_flags: npt.NDArray[np.bool_],
        required: np.ndarray,
        *,
        nearest_extra: int,
        nearest_sizes: np.ndarray | None = None,
        destination_time_s: np.ndarray | None = None,
        destination_energy_kj: np.ndarray | None = None,
        driving_energy_params: tuple[float, float, float] | None = None,
        bin_widths: tuple[float, float, float],
        bin_counts: tuple[int, int, int],
    ) -> None:
        od_flags = np.asarray(od_flags)
        counts = np.asarray(counts)
        nearest_flags = np.asarray(nearest_flags)
        required = np.asarray(required)
        if nearest_sizes is None:
            nearest_sizes = nearest_flags.astype(np.int64)
        else:
            nearest_sizes = np.asarray(nearest_sizes)
        if destination_time_s is None:
            destination_time_s = np.zeros(len(od_flags), dtype=np.float64)
        else:
            destination_time_s = np.asarray(destination_time_s, dtype=np.float64)
        if destination_energy_kj is None:
            destination_energy_kj = np.zeros(len(od_flags), dtype=np.float64)
        else:
            destination_energy_kj = np.asarray(
                destination_energy_kj, dtype=np.float64
            )
        if driving_energy_params is None:
            driving_energy = np.zeros(3, dtype=np.float64)
            use_driving_energy = np.zeros(1, dtype=np.bool_)
        else:
            driving_energy = np.asarray(driving_energy_params, dtype=np.float64)
            use_driving_energy = np.ones(1, dtype=np.bool_)
        if (
            od_flags.ndim != 1
            or od_flags.dtype != np.bool_
            or counts.ndim != 2
            or counts.shape[0] != len(od_flags)
            or not np.issubdtype(counts.dtype, np.number)
            or not np.isfinite(counts).all()
            or np.any(counts < 0)
            or nearest_flags.ndim != 2
            or nearest_flags.shape[0] != len(od_flags)
            or nearest_flags.dtype != np.bool_
            or destination_time_s.shape != od_flags.shape
            or not np.isfinite(destination_time_s).all()
            or np.any(destination_time_s < 0)
            or destination_energy_kj.shape != od_flags.shape
            or not np.isfinite(destination_energy_kj).all()
            or np.any(destination_energy_kj < 0)
            or driving_energy.shape != (3,)
            or not np.isfinite(driving_energy).all()
            or (
                use_driving_energy[0]
                and (
                    driving_energy[0] <= 0
                    or driving_energy[1] < driving_energy[0]
                    or driving_energy[2] <= 1
                )
            )
            or nearest_sizes.shape != nearest_flags.shape
            or not np.issubdtype(nearest_sizes.dtype, np.number)
            or not np.isfinite(nearest_sizes).all()
            or np.any(nearest_sizes < 0)
            or np.any(nearest_sizes != np.floor(nearest_sizes))
            or np.any(nearest_sizes > np.iinfo(np.int64).max)
            or np.any(nearest_flags != (nearest_sizes > 0))
            or required.shape != (nearest_flags.shape[1],)
            or not np.issubdtype(required.dtype, np.integer)
            or np.any(required < 0)
            or not isinstance(nearest_extra, int)
            or nearest_extra < 0
            or len(bin_widths) != 3
            or any(not np.isfinite(value) or value <= 0 for value in bin_widths)
            or len(bin_counts) != 3
            or any(not isinstance(value, int) or value <= 0 for value in bin_counts)
        ):
            raise ValueError("invalid destination flags, counts, limits or bins")
        n = len(od_flags)
        self.od_flags = od_flags
        self.counts = counts.astype(np.float64, copy=False)
        self.nearest_flags = nearest_flags
        self.nearest_sizes = nearest_sizes.astype(np.int64, copy=False)
        self.nearest_limits = required.astype(np.int64) + nearest_extra
        self.destination_time_s = destination_time_s
        self.destination_energy_kj = destination_energy_kj
        self.driving_energy = driving_energy
        self.use_driving_energy = use_driving_energy
        self._cutoff_s = np.full(1, np.inf, dtype=np.float64)
        self._intra_node = np.full(1, -1, dtype=np.int64)
        self._intra_costs = np.zeros(4, dtype=np.float64)
        self.bin_widths = np.asarray(bin_widths, dtype=np.float64)
        self.od_nodes = np.empty(n, dtype=np.int32)
        self.od_costs = np.empty((n, 4), dtype=np.float64)
        self._od_count = np.zeros(1, dtype=np.int64)
        self.curves = tuple(
            np.zeros((counts.shape[1], bins), dtype=np.float64) for bins in bin_counts
        )
        maximum = int(self.nearest_limits.max(initial=0))
        self.nearest_nodes = np.empty((len(required), maximum), dtype=np.int32)
        self.nearest_values = np.empty((len(required), maximum), dtype=np.int64)
        self.nearest_costs = np.empty((len(required), maximum, 3), dtype=np.float64)
        self.nearest_counts = np.zeros(len(required), dtype=np.int64)
        self.nearest_totals = np.zeros(len(required), dtype=np.int64)
        self._overflow = np.zeros(1, dtype=np.int8)
        self.arrays = (
            self.od_flags,
            self.counts,
            self.nearest_flags,
            self.nearest_sizes,
            self.nearest_limits,
            self.bin_widths,
            self.od_nodes,
            self.od_costs,
            self._od_count,
            self.curves[0],
            self.curves[1],
            self.curves[2],
            self.nearest_nodes,
            self.nearest_values,
            self.nearest_costs,
            self.nearest_counts,
            self.nearest_totals,
            self._overflow,
            self.destination_time_s,
            self.destination_energy_kj,
            self._cutoff_s,
            self.driving_energy,
            self.use_driving_energy,
            self._intra_node,
            self._intra_costs,
        )

    @property
    def od_count(self) -> int:
        return int(self._od_count[0])

    def reset(self) -> None:
        """Clear product counts and bins before a search."""
        self._od_count.fill(0)
        self.nearest_counts.fill(0)
        self.nearest_totals.fill(0)
        self._overflow.fill(0)
        for curve in self.curves:
            curve.fill(0)

    def set_cutoff(self, cutoff_s: float) -> None:
        """Set the total door-to-door cutoff for the next search."""
        self._cutoff_s[0] = cutoff_s

    def set_intra_cell(
        self,
        node: int,
        time_s: float,
        network_time_s: float,
        distance_m: float,
        energy_kj: float,
    ) -> None:
        """Set the origin's intra-cell costs, in s, m and kJ, until replaced."""
        costs = np.asarray(
            (time_s, network_time_s, distance_m, energy_kj), dtype=np.float64
        )
        if (
            not 0 <= node < len(self.od_flags)
            or not np.isfinite(costs).all()
            or np.any(costs < 0)
            or network_time_s > time_s
        ):
            raise ValueError("invalid intra-cell node or costs")
        self._intra_node[0] = node
        self._intra_costs[:] = costs


class AtlasProducts:
    """Time-only products; first count column is jobs, others are equipment."""

    def __init__(
        self,
        opportunity_counts: np.ndarray,
        nearest_flags: npt.NDArray[np.bool_],
        site_indptr: npt.NDArray[np.integer],
        site_indices: npt.NDArray[np.integer],
        site_classes: npt.NDArray[np.integer],
        *,
        nature_class_count: int,
        destination_time_s: np.ndarray,
        thresholds_s: tuple[float, float],
        stop_when_complete: bool = False,
    ) -> None:
        opportunity_counts = np.asarray(opportunity_counts, dtype=np.float64)
        nearest_flags = np.asarray(nearest_flags)
        if any(
            not np.issubdtype(np.asarray(values).dtype, np.integer)
            for values in (site_indptr, site_indices, site_classes)
        ):
            raise ValueError("atlas site indices and classes must be integers")
        site_indptr = np.asarray(site_indptr, dtype=np.int64)
        site_indices = np.asarray(site_indices, dtype=np.int64)
        site_classes = np.asarray(site_classes, dtype=np.int64)
        destination_time_s = np.asarray(destination_time_s, dtype=np.float64)
        thresholds = np.asarray(thresholds_s, dtype=np.float64)
        if (
            opportunity_counts.ndim != 2
            or not np.isfinite(opportunity_counts).all()
            or np.any(opportunity_counts < 0)
            or np.any(
                opportunity_counts[:, 1:] != np.floor(opportunity_counts[:, 1:])
            )
            or nearest_flags.shape != opportunity_counts.shape
            or nearest_flags.dtype != np.bool_
            or np.any(nearest_flags & (opportunity_counts <= 0))
            or not np.array_equal(
                nearest_flags[:, 1:], opportunity_counts[:, 1:] > 0
            )
            or site_indptr.shape != (opportunity_counts.shape[0] + 1,)
            or site_indptr[0] != 0
            or site_indptr[-1] != len(site_indices)
            or np.any(np.diff(site_indptr) < 0)
            or site_indices.ndim != 1
            or site_classes.ndim != 1
            or type(nature_class_count) is not int
            or nature_class_count <= 0
            or np.any(site_classes < 0)
            or np.any(site_classes >= nature_class_count)
            or np.any(site_indices < 0)
            or np.any(site_indices >= len(site_classes))
            or destination_time_s.shape != (opportunity_counts.shape[0],)
            or not np.isfinite(destination_time_s).all()
            or np.any(destination_time_s < 0)
            or thresholds.shape != (2,)
            or not np.isfinite(thresholds).all()
            or np.any(thresholds <= 0)
            or np.any(np.diff(thresholds) <= 0)
            or type(stop_when_complete) is not bool
        ):
            raise ValueError("invalid atlas opportunity, site or threshold arrays")
        self.opportunity_counts = opportunity_counts
        self.nearest_flags = nearest_flags
        self.site_indptr = site_indptr
        self.site_indices = site_indices
        self.site_classes = site_classes
        self.visited_sites = np.zeros(len(site_classes), dtype=np.bool_)
        self.destination_time_s = destination_time_s
        self.thresholds_s = thresholds
        self.counts_by_threshold = np.zeros(
            (opportunity_counts.shape[1], len(thresholds)), dtype=np.float64
        )
        self.nearest_times_s = np.full(
            opportunity_counts.shape[1], np.inf, dtype=np.float64
        )
        self.nature_counts_by_threshold = np.zeros(
            (nature_class_count + 1, len(thresholds)), dtype=np.int64
        )
        self.nature_nearest_times_s = np.full(
            nature_class_count + 1, np.inf, dtype=np.float64
        )
        self._origin_node = np.full(1, -1, dtype=np.int64)
        self._cutoff_s = np.full(1, np.inf, dtype=np.float64)
        self._initial_remaining = (
            opportunity_counts.shape[1] + nature_class_count
            if stop_when_complete else -1
        )
        self._remaining = np.array([self._initial_remaining], dtype=np.int64)
        self.arrays = (
            self.opportunity_counts,
            self.nearest_flags,
            self.site_indptr,
            self.site_indices,
            self.site_classes,
            self.visited_sites,
            self.destination_time_s,
            self.thresholds_s,
            self.counts_by_threshold,
            self.nearest_times_s,
            self.nature_counts_by_threshold,
            self.nature_nearest_times_s,
            self._origin_node,
            self._cutoff_s,
            self._remaining,
        )

    def reset(self) -> None:
        """Reset metrics and distinct-site marks before each origin."""
        self.visited_sites.fill(False)
        self.counts_by_threshold.fill(0)
        self.nearest_times_s.fill(np.inf)
        self.nature_counts_by_threshold.fill(0)
        self.nature_nearest_times_s.fill(np.inf)
        self._remaining[0] = self._initial_remaining

    def set_origin(self, node: int) -> None:
        if not 0 <= node < len(self.opportunity_counts):
            raise ValueError("atlas origin node is outside the graph")
        self._origin_node[0] = node

    def set_cutoff(self, cutoff_s: float) -> None:
        if not np.isfinite(cutoff_s) or cutoff_s < 0:
            raise ValueError("atlas cutoff must be finite and non-negative")
        self._cutoff_s[0] = cutoff_s


@njit(cache=True)
def record_atlas_settled(node, time_s, arrays):
    """Accumulate the atlas metrics without distance or energy state."""
    (
        opportunity_counts,
        nearest_flags,
        site_indptr,
        site_indices,
        site_classes,
        visited_sites,
        destination_time_s,
        thresholds_s,
        counts_by_threshold,
        nearest_times_s,
        nature_counts_by_threshold,
        nature_nearest_times_s,
        origin_node,
        cutoff_s,
        remaining,
    ) = arrays
    own_cell = node == origin_node[0]
    total_time_s = 0.0 if own_cell else time_s + destination_time_s[node]
    if total_time_s > cutoff_s[0]:
        return
    for kind in range(opportunity_counts.shape[1]):
        if nearest_flags[node, kind] and total_time_s < nearest_times_s[kind]:
            if remaining[0] >= 0 and not np.isfinite(nearest_times_s[kind]):
                remaining[0] -= 1
            nearest_times_s[kind] = total_time_s
        value = opportunity_counts[node, kind]
        if value == 0:
            continue
        for threshold in range(len(thresholds_s)):
            if total_time_s < thresholds_s[threshold]:
                counts_by_threshold[kind, threshold] += value
    for position in range(site_indptr[node], site_indptr[node + 1]):
        site = site_indices[position]
        if visited_sites[site]:
            continue
        visited_sites[site] = True
        nature_class = site_classes[site]
        if total_time_s < nature_nearest_times_s[nature_class]:
            if remaining[0] >= 0 and not np.isfinite(
                nature_nearest_times_s[nature_class]
            ):
                remaining[0] -= 1
            nature_nearest_times_s[nature_class] = total_time_s
        if total_time_s < nature_nearest_times_s[-1]:
            nature_nearest_times_s[-1] = total_time_s
        for threshold in range(len(thresholds_s)):
            if total_time_s < thresholds_s[threshold]:
                nature_counts_by_threshold[nature_class, threshold] += 1
                nature_counts_by_threshold[-1, threshold] += 1


@njit(cache=True)
def atlas_can_stop(time_s, arrays):
    """Test whether all counts and nearest door-to-door times are final, in seconds."""
    thresholds_s = arrays[7]
    nearest_times_s = arrays[9]
    nature_nearest_times_s = arrays[11]
    remaining = arrays[14]
    if remaining[0] != 0 or time_s < thresholds_s[-1]:
        return False
    # Non-negative destination legs make the search frontier a lower bound.
    for nearest in nearest_times_s:
        if time_s < nearest:
            return False
    for nearest in nature_nearest_times_s:
        if time_s < nearest:
            return False
    return True


@njit(cache=True)
def record_settled(
    node,
    time_s,
    network_time_s,
    distance_m,
    energy_kj,
    free_flow_time_s,
    arrays,
):
    """Update all flagged products when a destination settles."""
    (
        od_flags,
        counts,
        nearest_flags,
        nearest_sizes,
        limits,
        widths,
        od_nodes,
        od_costs,
        od_count,
        time_curve,
        distance_curve,
        energy_curve,
        nearest_nodes,
        nearest_values,
        nearest_costs,
        nearest_counts,
        nearest_totals,
        overflow,
        destination_time_s,
        destination_energy_kj,
        cutoff_s,
        driving_energy,
        use_driving_energy,
        intra_node,
        intra_costs,
    ) = arrays
    is_intra = node == intra_node[0]
    total_time_s = intra_costs[0] if is_intra else time_s + destination_time_s[node]
    if total_time_s > cutoff_s[0]:
        return
    if is_intra:
        network_time_s = intra_costs[1]
        distance_m = intra_costs[2]
        total_energy_kj = intra_costs[3]
    driving_energy_kj = 0.0
    if use_driving_energy[0] and not is_intra:
        if free_flow_time_s > 0:
            rho = network_time_s / free_flow_time_s
        elif network_time_s > 0:
            rho = np.inf
        else:
            rho = 1.0
        congestion = (rho - 1.0) / (driving_energy[2] - 1.0)
        congestion = min(max(congestion, 0.0), 1.0)
        rate = driving_energy[0] + (driving_energy[1] - driving_energy[0]) * congestion
        driving_energy_kj = rate * network_time_s / 60.0
    if not is_intra:
        total_energy_kj = energy_kj + driving_energy_kj + destination_energy_kj[node]
    if od_flags[node] or is_intra:
        position = od_count[0]
        od_nodes[position] = node
        od_costs[position, 0] = total_time_s
        od_costs[position, 1] = distance_m
        od_costs[position, 2] = total_energy_kj
        od_costs[position, 3] = network_time_s
        od_count[0] += 1
    for kind in range(counts.shape[1]):
        value = counts[node, kind]
        if value == 0:
            continue
        time_bin = int(np.floor(total_time_s / widths[0]))
        distance_bin = int(np.floor(distance_m / widths[1]))
        energy_bin = int(np.floor(total_energy_kj / widths[2]))
        if (
            time_bin < 0
            or time_bin >= time_curve.shape[1]
            or distance_bin < 0
            or distance_bin >= distance_curve.shape[1]
            or energy_bin < 0
            or energy_bin >= energy_curve.shape[1]
        ):
            overflow[0] = 1
        else:
            time_curve[kind, time_bin] += value
            distance_curve[kind, distance_bin] += value
            energy_curve[kind, energy_bin] += value
    for kind in range(nearest_flags.shape[1]):
        if not nearest_flags[node, kind]:
            continue
        count = nearest_counts[kind]
        limit = limits[kind]
        if count:
            threshold_s = nearest_costs[kind, count - 1, 0]
            if nearest_totals[kind] >= limit and network_time_s > threshold_s:
                continue
            if count >= limit and total_time_s >= threshold_s:
                continue
        insertion = count
        while (
            insertion > 0
            and total_time_s < nearest_costs[kind, insertion - 1, 0]
        ):
            insertion -= 1
        if insertion == count and count >= limit:
            continue
        new_count = count + 1
        if new_count > limit:
            new_count = limit
        for position in range(new_count - 1, insertion, -1):
            nearest_nodes[kind, position] = nearest_nodes[kind, position - 1]
            nearest_values[kind, position] = nearest_values[kind, position - 1]
            for cost_index in range(3):
                nearest_costs[kind, position, cost_index] = (
                    nearest_costs[kind, position - 1, cost_index]
                )
        if insertion >= new_count:
            continue
        nearest_nodes[kind, insertion] = node
        nearest_values[kind, insertion] = nearest_sizes[node, kind]
        nearest_costs[kind, insertion, 0] = total_time_s
        nearest_costs[kind, insertion, 1] = distance_m
        nearest_costs[kind, insertion, 2] = total_energy_kj
        cumulative = 0
        retained = 0
        while retained < new_count:
            cumulative += nearest_values[kind, retained]
            retained += 1
            if cumulative >= limit:
                break
        nearest_counts[kind] = retained
        nearest_totals[kind] = cumulative
