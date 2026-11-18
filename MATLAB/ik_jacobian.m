function [J, penXY] = ik_jacobian(q)
%IK_JACOBIAN Evaluate the Group 2 v8 planar Jacobian and pen position.
%   q = [slide_mm; pen_angle_rad]. The slide moves along CAD +Y.
%   Positive pen rotation is counterclockwise from CAD -Y.
%   Columns of J correspond to slide displacement and pen rotation.
%   The optional penXY output is [x; y] in the CAD frame in mm.

    validateattributes(q, {'numeric'}, {'real', 'finite', 'vector', 'numel', 2});
    q = double(q(:));

    armLengthMm = 50;
    pivotAtHomeMm = [0.3; 6.797774795];
    sinTheta = sin(q(2));
    cosTheta = cos(q(2));

    J = [0, armLengthMm * cosTheta;
         1, armLengthMm * sinTheta];
    penXY = pivotAtHomeMm + [armLengthMm * sinTheta;
                            q(1) - armLengthMm * cosTheta];
end
