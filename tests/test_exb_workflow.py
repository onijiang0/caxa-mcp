from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import patch

from caxa_mcp import exb_workflow as exb


def circle(x, y, *, radius=5, entity_id=1, block_id=-5, layer="孔层"):
    return NS(id=entity_id, block_id=block_id, kind="Circle", style=NS(layer_name=layer, layer_id=3),
              attributes=NS(hide_flag_raw=0),
              geometry=NS(center=(x, y, 0), radius=radius, x_axis=(1, 0, 0),
                          y_axis=(0, 1, 0), stored_axes=None))


def stored(*entities, diagnostics=(), unsupported=0):
    return NS(entities=entities, spaces=(NS(id=-7, block_id=-5, current_ucs_id=0, name=NS(value="图纸")),),
              profile="test-only", file_info=NS(product_build=NS(value="test")), units=None,
              coordinate_system="stored_block_coordinates", styles=NS(complete=True),
              space_context=NS(complete=True),
              report=NS(complete=not diagnostics and not unsupported, unsupported_entity_count=unsupported,
                        diagnostics=[NS(code=code) for code in diagnostics]))


class ExbWorkflowTests(TestCase):
    def setUp(self):
        scratch = TemporaryDirectory(prefix="caxa-exb-test-")
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name).resolve()
        self.source = self.root / "原图.exb"
        self.source.write_bytes(b"a simulated EXB before editing")
        self.revision = exb._revision(self.source.read_bytes())
        self.out = self.root / "新图.exb"
        reader = patch.object(exb, "_reader", return_value=NS(DEFAULT_MAX_FILE_BYTES=4096))
        decoder = patch.object(exb, "_decode")
        reader.start()
        self.addCleanup(reader.stop)
        self.decode = decoder.start()
        self.addCleanup(decoder.stop)

    def prepare(self, document, revision=None):
        self.decode.return_value = document
        return exb.prepare_hole_resize(str(self.source), str(self.out), [(0, 0)], 10, 12,
                                       self.revision if revision is None else revision, layer="孔层")

    def test_known_partial_is_reported_but_unknown_entity_refuses_plan(self):
        known = stored(circle(0, 0), circle(30, 0), circle(0, 0, block_id=99),
                       diagnostics=("unsupported_dimension_semantics",))
        plan, result = self.prepare(known)
        self.assertFalse(result["reader_complete"])
        self.assertTrue(result["circle_edit_coverage"])
        self.assertEqual(result["targets"][0]["perimeter_points"][0], (5, 0))
        self.assertEqual(plan.working.read_bytes(), self.source.read_bytes())
        self.assertFalse(self.out.exists())
        with self.assertRaisesRegex(ValueError, "unreadable entities"):
            self.prepare(stored(circle(0, 0), unsupported=1))

    def test_layer_cannot_hide_coincident_targets_or_destination_circle(self):
        with self.assertRaisesRegex(ValueError, "one distinct circle"):
            self.prepare(stored(circle(0, 0), circle(0, 0, entity_id=2, layer="干扰层")))
        with self.assertRaisesRegex(ValueError, "overlap"):
            self.prepare(stored(circle(0, 0), circle(0, 0, entity_id=2, radius=6)))
        self.assertEqual(set(self.root.iterdir()), {self.source})

    def test_revision_from_inspection_is_required_before_creating_copy(self):
        with self.assertRaisesRegex(ValueError, "since inspection"):
            self.prepare(stored(circle(0, 0)), revision="outdated")
        self.decode.assert_not_called()
        self.assertEqual(set(self.root.iterdir()), {self.source})

    def test_redirected_working_copy_cannot_be_saved_or_published(self):
        plan, _ = self.prepare(stored(circle(0, 0)))
        plan.working.unlink()
        plan.working.hardlink_to(self.source)
        with self.assertRaisesRegex(ValueError, "redirected"):
            exb.checked_working_copy(plan)
        with self.assertRaisesRegex(ValueError, "redirected"):
            exb.verify_hole_resize(plan)
        self.assertEqual(exb._revision(self.source.read_bytes()), self.revision)
        self.assertFalse(self.out.exists())

    def test_readback_verifies_actual_geometry_and_flags_uncertain_old_note(self):
        line = NS(block_id=-5, kind="Line", style=NS(layer_id=3),
                  geometry=NS(start=(1, 2, 0), end=(4, 5, 0)))
        note = NS(id=77, block_id=-5, kind="Text", geometry=NS(contents="4×%%c10 (not Ø100)"))
        unrelated = circle(20, 20, entity_id=9)
        original = self.source.read_bytes()
        plan, _ = self.prepare(stored(circle(0, 0), unrelated, line, note))
        work_bytes = b"a simulated EXB after CAXA edited it"
        plan.working.write_bytes(work_bytes)
        edited = circle(0, 0, radius=6.00000002, entity_id=5)
        self.decode.return_value = stored(edited, circle(20, 20, radius=6), line, note)
        with self.assertRaisesRegex(ValueError, "Another stored circle"):
            exb.verify_hole_resize(plan)
        line.geometry.end = (4, 6, 0)
        self.decode.return_value = stored(edited, unrelated, line, note)
        with self.assertRaisesRegex(ValueError, "basic geometry changed"):
            exb.verify_hole_resize(plan)
        self.assertFalse(self.out.exists())
        line.geometry.end = (4, 5, 0)
        verified = exb.verify_hole_resize(plan)
        self.assertEqual(verified["targets"][0]["entity_id"], 5)
        self.assertEqual(verified["targets"][0]["source_entity_id"], 1)
        self.assertEqual(verified["unchanged_other_circles"], 1)
        self.assertEqual(verified["verified_other_geometry_types"], ["Line"])
        self.assertEqual(verified["possible_old_diameter_annotations"]["match_count"], 1)
        self.assertFalse(verified["reopened_in_caxa"])
        self.assertEqual(self.out.read_bytes(), work_bytes)
        self.assertEqual(self.source.read_bytes(), original)

    def test_output_is_not_replaced_and_source_is_rechecked_before_publish(self):
        plan, _ = self.prepare(stored(circle(0, 0)))
        plan.working.write_bytes(b"an edited EXB working copy")

        def appears_during_readback(_):
            self.out.write_bytes(b"other workflow's file")
            return stored(circle(0, 0, radius=6))

        self.decode.side_effect = appears_during_readback
        with self.assertRaises(FileExistsError):
            exb.verify_hole_resize(plan)
        self.assertEqual(self.out.read_bytes(), b"other workflow's file")
        self.out.unlink()

        def source_changes_during_readback(_):
            self.source.write_bytes(b"source changed by another workflow")
            return stored(circle(0, 0, radius=6))

        self.decode.side_effect = source_changes_during_readback
        with self.assertRaisesRegex(ValueError, "original EXB changed"):
            exb.verify_hole_resize(plan)
        self.assertFalse(self.out.exists())
        self.assertEqual(list(self.root.glob('.caxa-verified-*.exb')), [])
        self.assertTrue(plan.working.exists())

    def test_crx_open_failures_do_not_erase_a_prepared_copy_or_verified_output(self):
        from caxa_mcp import server

        self.decode.return_value = stored(circle(0, 0))
        with (
            patch.object(server, "_pending_exb_edit", None),
            patch.object(server.native, "open_exb", side_effect=FileNotFoundError("CAXA not found")) as open_,
        ):
            prepared = server.caxa_prepare_exb_hole_resize(str(self.source), str(self.out), [(0, 0)],
                                                          10, 12, self.revision, open_in_caxa=True)
            self.assertFalse(prepared["caxa_open"]["success"])
            self.assertFalse(self.out.exists())
            open_.assert_called_once_with(prepared["working_path"])
            Path(prepared["working_path"]).write_bytes(b"a saved working copy")
            self.decode.return_value = stored(circle(0, 0, radius=6))
            verified = server.caxa_verify_exb_hole_resize(prepared["edit_id"], reopen_in_caxa=True)
            self.assertEqual(verified["status"], "circles_verified")
            self.assertFalse(verified["reopened_in_caxa"])
            self.assertFalse(verified["caxa_open"]["success"])
            self.assertEqual(open_.call_args.args, (str(self.out),))
            self.assertEqual(self.out.read_bytes(), b"a saved working copy")
