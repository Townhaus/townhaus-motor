# Townhaus Motor enclosure

**Draft for fit testing.** The case measures 71.8 × 52.8 × 40.8 mm. It uses the field recorder's Pi Zero W mounts, shared USB opening, microSD scoop, rear lid hooks and two front screws. The BE-880 sits in a cradle inside the lid. The vLinker stays at the OBD port.

## Print the test pieces first

| Files | Check before printing the case |
| --- | --- |
| [fit-pi.stl](build/fit-pi.stl) | Mount the Pi, seat your power plug and check that you can remove the microSD card. |
| [fit-gps.stl](build/fit-gps.stl) and [gps-bar.stl](build/gps-bar.stl) | Check the receiver fit, cable exit and foam compression. The bar should sit flat on both posts with the receiver held gently in place. |
| [fit-screw.stl](build/fit-screw.stl) | Check the M3 thread fit in a lid post. |

The [assembly STEP](build/assembly.step) includes component envelopes for clearance checks. The model assumes a 28 × 28 × 11 mm BE-880 and 16.5 mm from the Pi board surface to the top of the seated Dupont housings. Measure your parts and change [params.py](params.py) if needed. The model leaves 3.1 mm between the plug tops and the receiver. Check the actual wire bends with the lid in place.

## Print and assemble

Print [base.stl](build/base.stl), [lid.stl](build/lid.stl) and [gps-bar.stl](build/gps-bar.stl) in their exported orientations. The lid prints outside face down. Check the slicer preview for support under the two hook tips and bridging across the rear USB opening. Use PLA for a bench fit and ASA for the car.

You'll need six M3×6 and two M3×10 pan-head screws, plus a small strip of soft foam tape. The screws form threads in the printed holes. Start them slowly and stop when snug.

1. With power disconnected, mount the Pi on the four standoffs using four M3×6 screws. Face the USB ports toward the shared opening and the card toward the scoop.
2. Place the lid outside face down. Set the receiver in the cradle with its **ceramic antenna against the lid** and its connector toward the vented front wall.
3. Put foam on the center of the retaining bar where it meets the metal shield. Aim for 0.6 mm of compressed foam. Keep it clear of the connector and battery. Attach the bar with two M3×6 screws. If the bar bows, adjust the foam or the cradle depth.
4. Follow the [wiring guide](../BE-880-wiring.pdf). Route the harness through the open front of the cradle, leaving slack for opening the lid. Insulate each unused lead. Keep the wires clear of the hooks and screw posts.
5. Engage the rear hooks, lower the lid and check that it sits flush without pressing on the plugs. Secure the front with two M3×10 screws.
6. Test GPS reception with the lid closed before securing the case in the car. Keep the lid facing the sky and the vents unobstructed.

## Rebuild

```sh
cd enclosure
uv run python enclosure.py
```

The build checks the modeled parts for collisions before exporting STL and STEP files to `build/`. The test pieces come from the same solids as the full case. The script models the connector and plug bodies. Check the flexible wires and screw fit on the bench.
