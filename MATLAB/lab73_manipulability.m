function [history, summary, fig] = lab73_manipulability()
%LAB73_MANIPULABILITY Compare two offline IK methods on the Group 2 CAD model.
%   history records each pose, distance to target, and SVD. summary reports
%   the final error and number of updates. fig plots the comparison.

    home = [0; 0];                         % [slide (mm); pen angle (rad)]
    [JHome, penHome] = ik_jacobian(home);
    armLengthMm = norm(JHome(:, 2));        % angular column has length L
    settings.jointScale = diag([1, 1/armLengthMm]);  % dq = scale * d[s; L*theta]
    settings.maxErrorStepMm = 1;
    settings.toleranceMm = 0.001;
    settings.maxIterations = 150;
    settings.damping = 0.05;

    scenarioNames = ["Home", "Near singular (model only)"];
    initialPoses = [home, [0; deg2rad(85)]];
    [~, nearTarget] = ik_jacobian([3; deg2rad(88)]);
    targets = [penHome + [1; 2], nearTarget];
    methodNames = ["DLS", "Jacobian transpose"];

    runs = cell(numel(scenarioNames), numel(methodNames));
    outcomes = runs;
    for scenario = 1:numel(scenarioNames)
        for method = 1:numel(methodNames)
            run = simulate_ik(initialPoses(:, scenario), targets(:, scenario), ...
                scenarioNames(scenario), methodNames(method), settings);
            runs{scenario, method} = run;
            final = run(end, :);
            outcomes{scenario, method} = table(final.Scenario, final.Method, ...
                final.Iteration, run.Error_mm(1), final.Error_mm, ...
                final.Error_mm <= settings.toleranceMm, final.Manipulability, ...
                'VariableNames', {'Scenario', 'Method', 'Updates', ...
                'InitialError_mm', 'FinalError_mm', 'Converged', 'FinalManipulability'});
        end
    end
    history = vertcat(runs{1, :}, runs{2, :});
    summary = vertcat(outcomes{1, :}, outcomes{2, :});
    disp(summary)

    fig = figure('Name', 'Group 2 Lab 7.3 | Offline IK comparison', ...
        'Color', 'w', 'Position', [100, 100, 1080, 780]);
    layout = tiledlayout(fig, 2, 2, 'TileSpacing', 'compact', 'Padding', 'compact');
    colors = [0.04, 0.37, 0.65; 0.77, 0.31, 0.09];
    for scenario = 1:numel(scenarioNames)
        ax = nexttile(layout);
        hold(ax, 'on');
        for method = 1:numel(methodNames)
            run = runs{scenario, method};
            plot(ax, run.Iteration, max(run.Error_mm, eps), ...
                'Color', colors(method, :), 'LineWidth', 1.8, ...
                'DisplayName', methodNames(method));
        end
        ax.YScale = 'log';
        yline(ax, settings.toleranceMm, 'k:', 'DisplayName', '0.001 mm tolerance');
        grid(ax, 'on');
        title(ax, scenarioNames(scenario));
        xlabel(ax, 'Iteration');
        ylabel(ax, 'Distance to target (mm)');
        legend(ax, 'Location', 'northeast');
    end

    ax = nexttile(layout);
    hold(ax, 'on');
    for method = 1:numel(methodNames)
        run = runs{2, method};
        plot(ax, run.Iteration, run.Manipulability, ...
            'Color', colors(method, :), 'LineWidth', 1.8, ...
            'DisplayName', methodNames(method));
    end
    grid(ax, 'on');
    title(ax, 'Manipulability near the singularity');
    xlabel(ax, 'Iteration');
    ylabel(ax, '\mu = \sigma_1\sigma_2 (unitless)');
    legend(ax, 'Location', 'northeast');

    plot_ellipses(nexttile(layout), settings.jointScale);
end

function run = simulate_ik(q, target, scenario, method, settings)
    samples = nan(settings.maxIterations + 1, 10);
    for iteration = 0:settings.maxIterations
        [J, penXY] = ik_jacobian(q);
        A = J * settings.jointScale;
        singularValues = svd(A);
        errorXY = target - penXY;
        distanceMm = norm(errorXY);
        clampedDistanceMm = min(settings.maxErrorStepMm, distanceMm);
        samples(iteration + 1, :) = [iteration, q(1), rad2deg(q(2)), penXY.', ...
            distanceMm, clampedDistanceMm, singularValues.', prod(singularValues)];

        if distanceMm <= settings.toleranceMm || iteration == settings.maxIterations
            break
        end

        if method == "DLS"
            dq = ik_dls_delta(J, errorXY, settings.jointScale, ...
                settings.damping, settings.maxErrorStepMm);
        else
            % Gain makes the strongest response of the local linear model one.
            gain = 1 / singularValues(1)^2;
            deltaXY = (clampedDistanceMm / distanceMm) * errorXY;
            dq = settings.jointScale * (gain * (A.' * deltaXY));
        end
        q = q + dq;
    end

    run = array2table(samples(1:iteration + 1, :), 'VariableNames', ...
        {'Iteration', 'Slide_mm', 'PenAngle_deg', 'PenX_mm', 'PenY_mm', ...
        'Error_mm', 'ClampedError_mm', 'Sigma1', 'Sigma2', 'Manipulability'});
    run = addvars(run, repmat(scenario, height(run), 1), ...
        repmat(method, height(run), 1), 'Before', 'Iteration', ...
        'NewVariableNames', {'Scenario', 'Method'});
end

function plot_ellipses(ax, jointScale)
    hold(ax, 'on');
    anglesDeg = [0, 60, 85, 90];
    styles = {'-', '-', '--', ':'};
    colors = [0.24, 0.48, 0.66; 0.11, 0.52, 0.40; ...
        0.83, 0.35, 0.14; 0.18, 0.18, 0.20];
    t = linspace(0, 2*pi, 361);
    unitCircle = [cos(t); sin(t)];
    for pose = 1:numel(anglesDeg)
        A = ik_jacobian([0; deg2rad(anglesDeg(pose))]) * jointScale;
        [U, S, ~] = svd(A);
        ellipseXY = U * S * unitCircle;
        plot(ax, ellipseXY(1, :), ellipseXY(2, :), styles{pose}, ...
            'LineWidth', 1.8, 'Color', colors(pose, :), ...
            'DisplayName', sprintf('%d%c', anglesDeg(pose), char(176)));
    end
    axis(ax, 'equal');
    xlim(ax, [-1.55, 1.55]);
    ylim(ax, [-1.55, 1.55]);
    grid(ax, 'on');
    title(ax, 'SVD manipulability ellipses');
    xlabel(ax, 'Local X displacement (mm)');
    ylabel(ax, 'Local Y displacement (mm)');
    legend(ax, 'Location', 'eastoutside');
end
