function [qNext, dq] = ik_differential(q, targetXY, maxStepMm)
%IK_DIFFERENTIAL Take one Group 2 differential IK step toward a target.
%   q = [slide_mm; pen_angle_rad]. targetXY is [x; y] in CAD mm.
%   maxStepMm caps the requested Cartesian displacement (default 1 mm).
%   qNext and dq are column vectors in mm and rad, respectively.

    if nargin < 3
        maxStepMm = 1;
    end
    validateattributes(targetXY, {'numeric'}, {'real', 'finite', 'vector', 'numel', 2});
    validateattributes(maxStepMm, {'numeric'}, {'real', 'finite', 'scalar', 'positive'});

    [J, penXY] = ik_jacobian(q);
    q = double(q(:));
    deltaXY = double(targetXY(:)) - penXY;
    distanceMm = norm(deltaXY);

    if distanceMm == 0
        dq = zeros(2, 1);
        qNext = q;
        return
    end

    % The two Jacobian columns align as cos(theta) approaches zero.
    if abs(cos(q(2))) < 1e-6
        error('Group2IK:SingularJacobian', ...
            'The Jacobian is singular or nearly singular at this pen angle.');
    end

    if distanceMm > maxStepMm
        deltaXY = (double(maxStepMm) / distanceMm) * deltaXY;
    end
    dq = J \ deltaXY;
    qNext = q + dq;
end
