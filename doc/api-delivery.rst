Proof Delivery
==============

.. automodule:: pantograph.delivery
    :members: ProofDelivery, LocalContextItem, VerificationReport,
        FreshReplVerifier, RejectReason, DeliveryStatus, export_proof,
        verify_delivery
    :undoc-members:

Compatibility export API
------------------------

.. automodule:: pantograph.export
    :members: ProofExport, LocalHypothesis, FreshRepl, RejectReason,
        build_export, build_hypotheses, verify
    :undoc-members:

End-to-end acceptance scenario:

.. code-block:: powershell

    .venv\\Scripts\\python.exe examples\\independent_proof_delivery.py
