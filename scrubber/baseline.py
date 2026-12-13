"""The M0 negative control. Never use on real data."""

from .interface import Evidence, Result


class PassThrough:
    def run(self, item: Evidence) -> Result:
        # Fixture decoding is a benchmark service, not a scrubber or a release path.
        from testpack.formats import inspect_fixture, office_metadata

        text, images = inspect_fixture(item.name, item.data)
        return Result(
            text=text,
            images=images,
            paths=(item.name,),
            metadata=office_metadata(item.name, item.data),
        )
