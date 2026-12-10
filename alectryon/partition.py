"""Position-preserving ordered partitions.

The implementation lives in :mod:`alectryon.core`; this module provides a
small, stable import surface for clients that only need partitioning helpers.
"""

from .core import Partition, PartitionError, PartitionSide, bipartition, \
    check_partition, partition, partition_by, partition_on, \
    partition_records, split_by, verify_partition

__all__ = [
    "Partition", "PartitionError", "PartitionSide",
    "partition", "partition_by", "partition_on", "partition_records",
    "split_by", "bipartition", "check_partition", "verify_partition",
]
