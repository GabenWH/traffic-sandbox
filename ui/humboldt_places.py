"""Local coordinates in map feet. Hand-set placements are interpretive, not surveyed."""

from ui.humboldt import project

# The college access diagram establishes adjacency. Place centerlines in the
# spaces between OSM shells. They never create links in the traffic graph.
WALKS = [
    [(-1470, 4154), (-1354, 4154), (-1260, 4160), (-1070, 4160), (-1010, 4120), (-965, 4110)],
    [(-1310, 4370), (-1310, 4216), (-1354, 4154), (-1354, 4000), (-1328, 3910), (-1320, 3875)],
    [(-1470, 4154), (-1480, 4096), (-1412, 4104), (-1354, 4154)],
    [(-1354, 4000), (-1318, 3970), (-1200, 3990), (-1145, 4032), (-1060, 4054)],
    [(-1318, 3970), (-1280, 3935), (-1210, 3935), (-1132, 3902)],
    [(-1060, 4054), (-999, 4072), (-965, 4110), (-897, 4130), (-815, 4160)],
    [(-1070, 4160), (-1074, 4185), (-1080, 4275), (-1089, 4294), (-1102, 4398)],
    [(-965, 4110), (-898, 4020), (-842, 3860), (-794, 3704), (-788, 3635)],
    [(-815, 4160), (-786, 4070), (-754, 3965), (-716, 3840), (-679, 3744), (-628, 3640)],
    [(-754, 3965), (-866, 3932)],
    [(-716, 3840), (-838, 3808)],
    [(-1033, 3633), (-1020, 3730), (-1040, 3792), (-1050, 3870), (-1034, 3912)],
    [(-1040, 3792), (-990, 3792)],
    [(-1050, 3870), (-1112, 3866)],
    [(-1570, 3650), (-1534, 3670), (-1534, 3710)],
    [(-794, 3704), (-679, 3744), (-598, 3680)],
    [(-1310, 3642), (-1325, 3578), (-1365, 3492)],
]
STOPS = [
    ("rts_eureka_nb", "5th & H", (-24570, -23186)),
    ("rts_eureka_sb", "4th & I", (-24316, -22822)),
    ("rts_arcata", "Arcata Transit Center", project(-124.08383, 40.86865)),
    ("rts_mckinleyville", "Central & School", (-7190, 24915)),
]
PLACES = [
    ("McKinleyville", (-7207, 27820)),
    ("Cal Poly Humboldt", (-1200, 4140)),
    ("Arcata", (-3200, 675)),
    ("Eureka", (-24626, -22879)),
]

# These anchors locate facilities, not attendance, occupancy or actual doors.
CAMPUS = {
    "cph_hinarr_hu_moulik": ("osm-building:way:1530938719", (-1867, 6788)),
    "cph_library_circle": ("osm-building:way:42175650", (-1518, 4152)),
}

# Overlapping records remain available for joins to the curated save.
# Render a single shell from each set of near-coincident buildings.
COVERED = frozenset(
    (
        "osm-building:relation:18968273",
        "osm-building:relation:18968274",
        "osm-building:way:1476564041",
    )
)
