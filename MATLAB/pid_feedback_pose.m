function [q, penXY, motorDeg] = pid_feedback_pose(line, degPerJointUnit, degAtCadZero)
%PID_FEEDBACK_POSE Decode one actualA,actualB row and recover the CAD pose.
%   Accepts a line with or without its LF/CRLF terminator. q is [mm; rad],
%   penXY is [x; y] in CAD mm, and motorDeg is [A; B] in shaft degrees.
    arguments
        line (1, 1) string
        degPerJointUnit (2, 1) double {mustBeReal, mustBeFinite}
        degAtCadZero (2, 1) double {mustBeReal, mustBeFinite}
    end

    if any(degPerJointUnit == 0)
        error('DualAxisPID:ZeroScale', 'Both motor conversion factors must be nonzero.');
    end

    numberPattern = '[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?';
    pairPattern = ['^[ \t]*(' numberPattern ')[ \t]*,[ \t]*(' ...
        numberPattern ')[ \t]*(?:\r?\n)?$'];
    tokens = regexp(char(line), pairPattern, 'tokens', 'once');
    motorDeg = str2double(tokens(:));
    if numel(motorDeg) ~= 2 || any(~isfinite(motorDeg))
        error('DualAxisPID:InvalidFeedback', 'Expected one finite actualA,actualB row.');
    end

    q = (motorDeg - degAtCadZero) ./ degPerJointUnit;
    [~, penXY] = ik_jacobian(q);
end
