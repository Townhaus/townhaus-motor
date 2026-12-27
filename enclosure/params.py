"""Every enclosure dimension, in millimetres.

Coordinates: looking down into the open case, x runs left to right and y runs
from the connector wall (rear, y=0) to the front wall. z=0 is the inside floor.

MEASURE marks an estimate. Replace it with a caliper reading before a full print.
"""

# Case
WALL = 2.4
FLOOR = 2.4
LID = 2.4
CORNER_RADIUS = 3.0
INNER_X = 67.0
INNER_Y = 48.0
INNER_Z = 36.0  # 3.1 mm above the seated Dupont plugs for the GPS harness

# Raspberry Pi Zero W, from the published board drawing
PI_X, PI_Y, PI_T = 65.0, 30.0, 1.4
PI_CORNER_RADIUS = 3.0
PI_HOLE_INSET = 3.5
PI_USB_X = 41.4  # data port centre, from the microSD edge
PI_PWR_X = 54.0  # power port centre
PI_SD_Y = 16.9  # card centre, from the connector edge
PI_LEFT_GAP = 0.5  # microSD edge to the left wall
PI_REAR_GAP = 1.0  # connector edge to the rear wall
STANDOFF_Z = 4.0
STANDOFF_D = 6.5

# Screws cut their own thread in these holes: M3x10 for the lid, M3x6 everywhere else.
# For heat-set inserts later, enlarge the holes to the supplier's size.
M3_HOLE_D, M3_HOLE_DEPTH = 2.6, 10.0
PI_HOLE_DEPTH = 5.0  # leaves 1.4 mm of floor under the screw
M3_CLEARANCE_D = 3.4
POST = 8.0  # square lid-screw posts in the two front corners

# Rear opening, shared by the USB adapter and power plug
PLUG_X, PLUG_Z = 12.0, 8.5  # from the field recorder fit test
MICRO_USB_Z = 1.5  # port centre above the board

# microSD opening
SD_SLOT_Y, SD_SLOT_Z = 13.0, 3.0
SD_Z = 0.8  # card centre above the board
SD_SCOOP_D = 18.0
SD_SCOOP_DEPTH = 1.4

# GPIO header with Dupont plugs, height above the board
HEADER_X, HEADER_Y, HEADER_Z = 51.0, 5.1, 16.5  # MEASURE height

# BE-880, ceramic side toward the lid and connector facing the front wall.
GPS_X, GPS_Y, GPS_Z = 28.0, 28.0, 11.0  # MEASURE actual board and shield stack
GPS_CENTER = (33.5, 18.0)
GPS_CLEARANCE = 0.6  # total clearance across each axis
GPS_GUIDE_Z, GPS_GUIDE_W = 3.0, 1.6
GPS_STOP_WIDTH = 3.0  # short front stops leave the plug and wires free
GPS_PLUG_X, GPS_PLUG_Y = 12.0, 6.0  # MEASURE plug and cable exit
GPS_PLUG_Z = 5.0  # MEASURE height below the antenna face
GPS_PAD_Z = 0.6  # compressed thickness of soft foam on the metal shield
GPS_POST_D = 6.5
GPS_POST_OFFSET = 19.5
GPS_BAR_Y, GPS_BAR_Z = 8.0, 2.4
GPS_HOLE_DEPTH = 5.0  # M3x6 through the bar
VENT_COUNT, VENT_PITCH = 9, 4.0
VENT_WIDTH, VENT_HEIGHT = 2.0, 14.0

HOOK_X = (8.0, 59.0)
HOOK_WIDTH = 10.0
HOOK_THICKNESS = 2.4
HOOK_DROP = 4.0
HOOK_NUB_Y, HOOK_NUB_Z = 1.2, 1.5
FIT = 0.3  # clearance around mating printed parts
