import sys

from mobgrid.od.compute import main

if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "parking-calibrate":
        from mobgrid.od.parking_calibration import main as parking_calibration_main

        raise SystemExit(parking_calibration_main(sys.argv[2:]))
    if len(sys.argv) > 1 and sys.argv[1] == "survey-check":
        from mobgrid.od.survey_check import main as survey_check_main

        raise SystemExit(survey_check_main(sys.argv[2:]))
    raise SystemExit(main())
