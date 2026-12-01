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

Mapped Call Activity Outputs
----------------------------

A Call Activity that can run while its parent application is also being edited should use an explicit output
contract.  The contract records the parent value when the call starts, compares it with the value when the call
finishes, and only applies outputs that the child actually changed.  Parent fields that are not in the contract are
left alone.

.. code-block:: python

   from SpiffWorkflow.bpmn.specs import DataInputMapping, DataOutputMapping

   call.input_mappings = [
       DataInputMapping(target='review_title', source='title'),
   ]
   call.output_mappings = [
       DataOutputMapping(target='own_status', source='status'),
       DataOutputMapping(target='title', source='review_title'),
       DataOutputMapping(target='obsolete_note', source='obsolete_note', clear_on_none=True),
   ]

Mappings support source/target aliases.  ``clear=True`` removes a target whenever the call finishes;
``clear_on_none=True`` treats a present ``None`` from the child as a clear.  A child can also return the
``CLEAR`` sentinel to request a clear without treating every null business value as a deletion.

When the child returns the value it originally saw, that field is considered unchanged and the current parent
value wins.  If both sides changed a shared field to different values, the Call Activity moves to ``WAITING``
instead of completing.  The rest of the child's outputs stay staged and can be inspected:

.. code-block:: python

   conflicts = task.get_data_conflicts()
   pending = task.get_pending_data()
   review = task.get_data_review()
   initial_child_data = task.task_spec.replay_initial_data(task)

   task.resolve_data_conflicts({'title': 'parent'})

``resolve_data_conflicts`` accepts ``parent``, ``child``, ``base``, ``clear``, or an explicit replacement value
for each field.  Once all conflicts are resolved, the staged outputs are applied and the completed child process
is not executed again.  A mapping can also declare ``on_conflict='parent'``, ``'child'``, ``'base'``, or
``'clear'`` to resolve that kind of conflict automatically.

The same mappings can be declared in a Spiff extension:

.. code-block:: xml

   <bpmn:extensionElements>
     <spiffworkflow:inputMappings>
       <spiffworkflow:dataInputMapping source="title" target="review_title"/>
     </spiffworkflow:inputMappings>
     <spiffworkflow:outputMappings defaultConflictPolicy="suspend">
       <spiffworkflow:dataOutputMapping source="review_title" target="title"/>
       <spiffworkflow:dataOutputMapping source="obsolete_note" target="obsolete_note"
                                        clearOnNone="true"/>
     </spiffworkflow:outputMappings>
   </bpmn:extensionElements>

Legacy behavior is unchanged when no output contract is supplied.  A Call Activity with no declared outputs still
receives the complete child result, and Data Input/Output Specifications continue to validate and copy the fields
declared in BPMN.

