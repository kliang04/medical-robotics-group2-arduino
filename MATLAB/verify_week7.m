function fig = verify_week7()
%VERIFY_WEEK7 Check Jacobian and differential IK on the Group 2 CAD model.

    home = [0; 0];
    [JHome, penAtHome] = ik_jacobian(home);
    assert(isequal(JHome, [0, 50; 1, 0]), 'Unexpected Jacobian at home.');
    assert(norm(penAtHome - [0.3; -43.202225205], inf) < 1e-10, ...
        'Unexpected pen position at home.');

    % Estimate both derivatives directly from changes in pen position.
    samples = [0, 2, -2; 0, deg2rad(4), deg2rad(-4)];
    increments = [1e-4, 0; 0, 1e-6];  % mm and rad
    maxJacobianError = 0;
    for q = samples
        J = ik_jacobian(q);
        numericJ = zeros(2);
        for column = 1:2
            h = increments(:, column);
            [~, pPlus] = ik_jacobian(q + h);
            [~, pMinus] = ik_jacobian(q - h);
            numericJ(:, column) = (pPlus - pMinus) / (2 * h(column));
        end
        maxJacobianError = max(maxJacobianError, max(abs(J - numericJ), [], 'all'));
    end
    assert(maxJacobianError < 1e-6, 'Jacobian differs from central differences.');

    qY = ik_differential(home, penAtHome + [0; 0.5]);
    assert(norm(qY - [0.5; 0], inf) < 1e-12, 'Pure Y should move only the slide.');
    [qSame, dqSame] = ik_differential(home, penAtHome);
    assert(isequal(qSame, home) && isequal(dqSame, zeros(2, 1)), ...
        'An already reached target should yield no motion.');

    singularStopped = false;
    try
        ik_differential([0; pi/2], penAtHome);
    catch exception
        if ~strcmp(exception.identifier, 'Group2IK:SingularJacobian')
            rethrow(exception)
        end
        singularStopped = true;
    end
    assert(singularStopped, 'The basic solver should stop at a singular pose.');

    % Request a mixed X/Y move, recomputing the Jacobian at each pose.
    offsetMm = [1; 2];
    target = penAtHome + offsetMm;
    maxStepMm = 1;
    toleranceMm = 1e-9;
    maxSteps = 12;
    q = home;
    penPath = nan(2, maxSteps + 1);
    penPath(:, 1) = penAtHome;
    err = nan(1, maxSteps + 1);
    err(1) = norm(target - penAtHome);

    for step = 1:maxSteps
        [q, dq] = ik_differential(q, target, maxStepMm);
        if step == 1
            assert(abs(norm(JHome * dq) - maxStepMm) < 1e-12, ...
                'The first requested Cartesian increment should be clamped.');
        end
        [~, penPath(:, step + 1)] = ik_jacobian(q);
        err(step + 1) = norm(target - penPath(:, step + 1));
        if err(step + 1) <= toleranceMm
            break
        end
    end
    err = err(1:step + 1);
    pathFromHome = penPath(:, 1:step + 1) - penAtHome;
    assert(err(end) <= toleranceMm && all(diff(err) < 0), ...
        'The mixed move should approach its target at every step.');

    % Check the final pose against the closed-form branch near home.
    exactTheta = asin(offsetMm(1) / 50);
    exactSlide = offsetMm(2) - 50 * (1 - cos(exactTheta));
    assert(norm(q - [exactSlide; exactTheta], inf) < 1e-8, ...
        'The iterative result differs from the closed-form solution.');

    fprintf('Max Jacobian entry difference: %.3g\n', maxJacobianError);
    fprintf('Pure Y, unchanged target, singular pose and step limit checks passed.\n');
    fprintf('Start error: %.6f mm\n', err(1));
    fprintf('End error after %d steps: %.3g mm\n', step, err(end));
    fprintf('Final slide: %.6f mm, final pen angle: %.6f deg\n', q(1), rad2deg(q(2)));

    fig = figure('Name', 'Group 2 Week 7 offline verification', ...
        'Color', 'w', 'Position', [100, 100, 900, 390]);
    tiledlayout(fig, 1, 2, 'TileSpacing', 'compact', 'Padding', 'compact');

    nexttile
    plot(pathFromHome(1, :), pathFromHome(2, :), 'o-', 'LineWidth', 1.5);
    hold on
    plot(offsetMm(1), offsetMm(2), 'rx', 'MarkerSize', 10, 'LineWidth', 1.5);
    axis equal
    xlim([-0.2, 1.2]); ylim([-0.2, 2.3]);
    grid on
    title('Pen position');
    xlabel('X from home (mm)'); ylabel('Y from home (mm)');
    legend('Model steps', 'Target', 'Location', 'northwest');

    nexttile
    semilogy(0:step, max(err, eps), 'o-', 'LineWidth', 1.5);
    grid on
    title('Distance to target');
    xlabel('Iteration'); ylabel('Position error (mm)');
    xticks(0:step);
end
