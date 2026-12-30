## Access the record tools

If `retrieve_nodes` is not visible, call it through the tool bridge:

```text
tool_call(name="retrieve_nodes", arguments={"query_text": "what to find"})
```

Use tool search only if that call reports the tool unavailable. Session Search
searches conversations; it does not replace ln-context record lookup.
