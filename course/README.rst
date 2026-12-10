==========================
 Device-interval course page
==========================

This directory contains a literate Rocq course about describing allowed device
positions with half-open intervals, rendered with Alectryon.

Files
=====

``device_intervals.rst``
   The main course page.  It keeps the two ways to get an empty range apart
   (equal bounds vs. an inverted condition), shows the original list and the
   actual interval for a legal sample, states the general membership theorem
   used by later declarations, distinguishes the included lower edge from the
   excluded upper edge, refuses to substitute an unrelated missing premise for
   real membership evidence, separates neighboring code blocks that happen to
   share a list length, and keeps a visible diagnostic for an invalid range
   while an ordinary example still reuses the checked results.

``build_bulk.py``
   Builds the 200-interval bulk record within the time budget.  It shards the
   intervals across parallel Alectryon processes, each with its own SerAPI
   session, and writes ``output/bulk_shards/manifest.json`` with the wall time
   and total record size.  Every shard starts with a representative ``Compute``
   that displays an evaluated interval.  Every 25th interval is written as a
   full ``Proof. … Qed.`` so its proof state is rendered; the others use a
   compact ``ltac:(…)`` term.  All 200 intervals are still kernel-checked, and
   the resulting record carries evaluation output, goal views, and notes.

``setenv.ps1``
   Configures ``PATH`` and the relative ``COQLIB``/``COQCORELIB`` paths needed
   by the Rocq 8.20 Windows build when it is spawned as a subprocess.

Building
========

Run the commands below from the repository root (PowerShell)::

   . .\course\setenv.ps1

   # Main course page (reST + Rocq -> HTML)
   .\.venv\Scripts\python.exe -m alectryon course\device_intervals.rst `
       -o course\output\device_intervals.html --coq-driver sertop

   # 200 independent short intervals (parallel shards)
   .\.venv\Scripts\python.exe course\build_bulk.py

The bulk run reports its own wall time and size checks in
``output/bulk_shards/manifest.json``: it targets at most 15 seconds and an
annotated record no larger than 8 MiB.  On this machine it completes in
roughly 11-14 seconds and produces about 0.2 MiB of HTML.  Parallel sharding is
necessary because each SerAPI session pays a multi-second fixed startup cost on
Windows, which a single serial 200-interval run cannot fit in the budget.

Why the environment script is needed
====================================

The installed Rocq 8.20 Windows build concatenates an *absolute* ``COQLIB``
onto the current working directory when the prover is launched as a
subprocess, so the standard library fails to load ("Cannot find a physical
path bound to logical path Prelude with prefix Coq.").  Supplying the library
as a path relative to the repository root avoids the bug; ``setenv.ps1``
computes those relative paths and points ``PATH`` at the toolchain that ships
``sertop`` (SerAPI), the driver Alectryon uses here to capture goals and
messages.
