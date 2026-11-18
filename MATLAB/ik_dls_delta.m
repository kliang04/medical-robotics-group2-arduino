function dq = ik_dls_delta(J, errorXY, jointScale, damping, maxStepMm)
%IK_DLS_DELTA Return one damped least-squares update in CAD joint units.
%   jointScale maps equivalent joint displacement back to [mm; rad].
    clampedError = errorXY / max(1, norm(errorXY) / maxStepMm);
    A = J * jointScale;
    dz = A.' * ((A * A.' + damping^2 * eye(2)) \ clampedError);
    dq = jointScale * dz;
end
