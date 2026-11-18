function [line, motorDeg] = pid_target_line(q, degPerJointUnit, degAtCadZero)
%PID_TARGET_LINE Encode absolute output-shaft targets as an A,B + LF line.
%   q = [slide_mm; pen_angle_rad]. degPerJointUnit is signed, with units
%   [motor A deg/mm; motor B deg/rad]. degAtCadZero is the firmware angle
%   pair at the CAD zero pose. Output motorDeg contains the encoded values.
    arguments
        q (2, 1) double {mustBeReal, mustBeFinite}
        degPerJointUnit (2, 1) double {mustBeReal, mustBeFinite}
        degAtCadZero (2, 1) double {mustBeReal, mustBeFinite}
    end

    if any(degPerJointUnit == 0)
        error('DualAxisPID:ZeroScale', 'Both motor conversion factors must be nonzero.');
    end

    motorDeg = degAtCadZero + degPerJointUnit .* q;
    if any(abs(motorDeg) > [30; 10])
        error('DualAxisPID:TargetLimit', ...
            'Targets must stay within firmware limits A +/-30 deg and B +/-10 deg.');
    end

    motorDeg = round(motorDeg, 6);
    line = sprintf('%.6f,%.6f\n', motorDeg(1), motorDeg(2));
end
