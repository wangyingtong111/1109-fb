Data
====

Data Objects
------------

Data Objects exist at the process level and are not visible to individual Tasks unless explicitly indicated (ie there
is a line from the Data Object to or from a Task).

All Workflows have a :code:`data` attribute; like :code:`Task.data`, it is just a dictionary, and this is where the
values for Data Objects are stored.

If a Data Object is to be made available to a Task, the value is copied from the Workflow data into the Task data
immediately before the Task becomes :code:`READY`; when the Task completes, the Data Object value is removed from the
Task data.

If value is to be written to a Data Object, it is stored in the Workflow data and removed from the Task data when the
Task completes.

Data Objects are always available to Gateways (even though you cannot draw a line on the diagram).

Data Inputs and Outputs
-----------------------

In complex workflows, it is useful to be able to specify required Data Inputs and Outputs, especially for Call Activities
given that they are external and might be shared across many different processes.

When you add a Data Input to a Call Activity, SpiffWorkflow will check that a variable with that name is available to
be copied into the activity and copy *only* the variables you've specified as inputs.  When you add a Data Output,
SpiffWorkflow will copy *only* the variables you've specified from the Call Activity at the end of the process.  If any
of the variables are missing, SpiffWorkflow will raise an error.

Our product customization Call Activity (:bpmn:`call_activity.bpmn`) does not require any input, but the output of the
process is the product name and quantity.  We can add corresponding Data Outputs for those.

If you use the alternate version of this Call Activity (:bpmn:`data_output.bpmn`) and choose a product that has
customizations, when you inspect the data after the Call Activity completes, you'll see that the customizations have been
removed.

To load this example (product D has two customizations):

.. code-block:: console

    ./runner.py -e spiff_example.spiff.file add -p order_product \
        -b bpmn/tutorial/{top_level,data_output}.bpmn \
        -d bpmn/tutorial/{shipping_costs,product_prices}.dmn

.. note::

   The BPMN spec allows *any* task to have Data Inputs and Outputs. Our modeler does not provide a way to add them to
   arbitrary tasks, but SpiffWorkflow will recognize them on any task if they are present in the BPMN XML.

Merging Parallel Branch Data by Business ID
-------------------------------------------

By default, converging parallel branches keep the behavior of :code:`DeepMerge`: lists are combined and branch data
is copied in completion order.  An opt-in business-ID strategy is available when several branches update fields of the
same business item.  It does not change the shape of unrelated form data and it is not enabled for existing workflows.

Add the strategy to the converging gateway:

.. code-block:: xml

   <bpmn:parallelGateway id="join">
     <bpmn:extensionElements>
       <spiffworkflow:mergeStrategy
           strategy="business_id"
           data="materials"
           key="id"
           conflictMode="record" />
     </bpmn:extensionElements>
     ...
   </bpmn:parallelGateway>

The configured collection may be a list or a mapping.  Each branch's collection is compared with the data at the
parallel split.  Fields that the branch did not actually change are treated as inherited parent values, not new
submissions.  Items with the same business ID are combined into one item, and newly introduced IDs retain the
branch order defined by the split, not the order in which the branches happen to finish.

The resulting items contain a :code:`_sources` property with a field-to-branch mapping.  A conflicting field is retained
at its parent value when one exists (or the first branch value when there is no parent value) and is listed in the
join task's :code:`_merge_conflicts` collection, together with the parent value and every branch submission:

.. code-block:: python

   {
       'item_id': 'M',
       'field': 'due',
       'base': 5,
       'submissions': [
           {'source': 'review', 'value': 7},
           {'source': 'second', 'value': 9},
       ],
   }

Set :code:`conflictMode="error"` to raise a conflict exception instead of recording it, or :code:`conflictMode="last"`
to use the last branch in business order.  Source labels and metadata property names can be adjusted with the
:code:`sourcesKey` and :code:`baseSource` attributes.

The same implementation is available directly through :code:`SpiffWorkflow.util.business_merge`.  Its
:code:`BusinessMergeState` supports incremental :code:`submit` and :code:`revoke` calls.  Revoking a branch removes
only the fields contributed by that branch; submissions from other branches remain available without being replayed.

